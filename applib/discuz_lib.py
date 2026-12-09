import sys
import os
import re
from lxml import etree
import json
import js2py
# #from datetime import datetime
# #from datetime import timedelta
#-#from urllib.parse import quote
from urllib.parse import urljoin
from urllib.parse import urlsplit
from urllib.parse import parse_qs
#from urllib.parse import urlparse
from itertools import repeat
from itertools import count
import importlib
import asyncio
from random import randint
from getpass import getuser
if getuser() != 'pi':  # orangepi 上不检查优惠券信息
    from selenium import webdriver
    from selenium.common.exceptions import NoSuchElementException
else:
    webdriver = None
    NoSuchElementException = None
import nest_asyncio
nest_asyncio.apply()
from IPython import embed
embed
if __name__ == '__main__':
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), os.path.pardir)))
sys.path.append(os.path.abspath(os.path.dirname(__file__)))
from applib.orm_lib import SisDB, ClDB
from applib.tools_lib import pcformat
from applib.cache_lib import RedisManager
from applib.conf_lib import getConf
from applib.net_lib import NetManager
from applib.log_lib import app_log
info, debug, warn, excep, error = app_log.info, app_log.debug, app_log.warning, app_log.exception, app_log.error

cached_js_check = None


class DiscuzManager(object):
    """获取discuz!论坛中的帖子内容
    """

    def __init__(self, conf_path='config/pn_conf.yaml', event_notify=None):
        self.conf_path = os.path.abspath(conf_path)
        self.conf = getConf(self.conf_path, root_key='discuz')

        self.loop = None
        self.event_notify = event_notify
        if self.conf['geckodriver'] not in sys.path:
            sys.path.append(self.conf['geckodriver'])
        self.net = None

    def init(self):
        """子类才调用
        """
        if self.net is None:
            self.net = NetManager(self.conf_path, self.loop, self.event_notify)

    async def login(self, login_conf):
        """登录操作
        """

    async def getPostList(self, loop=None):
        """获得帖子列表
        """
        data = None
        try:
            for _forum in self.conf['forum']:
                if not _forum['enabled']:
                    continue
                module_name, class_name = _forum['mgr'].split('.')
                module = importlib.import_module(module_name)
                mgr_class = getattr(module, class_name)
                mgr = mgr_class(self.conf_path, self.event_notify) if mgr_class else None
                if mgr:
                    try:
                        data = await mgr.getPostList(_forum, loop)
                    finally:
                        await mgr.clean()
                else:
                    info(f'找不到处理类 {_forum["mgr"]}')
        finally:
            await self.clean()

        return data

    async def getPost(self, title, url):
        """获得帖子内容, 目前只取开主内容，不取回帖内容
        """

    async def clean(self):
        """子类才调用
        """
        if self.net:
            await self.net.clean()
            self.net = None


class QiLanManager(DiscuzManager):
    """获取栖兰小筑的帖子内容
    """
    def __init__(self, conf_path='config/pn_conf.yaml', event_notify=None):
        super().__init__(conf_path, event_notify)
        self.init()
        self.cookie = None

    async def login(self, forum):
        """登录操作
        """
        data = None
        ff = webdriver.Firefox()
        try:
            ff.get(forum['login_url'])
            m = re.search('loginhash=([^"]+)"', ff.page_source)
            if m:
                h = m.group(1)
                ff.find_element_by_id('username_' + h).send_keys(forum['user'])
                ff.find_element_by_id('password3_' + h).send_keys(forum['password'])
                embed()
                m = re.search("updateseccode\('([^']+)'\)", ff.page_source)
                if m:
                    s = m.group(1)
                    ff.find_element_by_id('seccodeverify_' + s).click()
            l_c = ff.get_cookies()
            data = ';'.join('{name}={value}'.format(**c) for c in l_c)
        finally:
            ff.quit()

        return data

    async def getPostList(self, forum, loop):
        """获得帖子列表
        """
        data = None
        debug(f'fetching {forum["title"]} ...')
        for _sub in forum['subforum']:
            if not _sub['enabled']:
                continue
            debug(f'fetching sub forum {_sub["title"]}\n{_sub["url"]} ...')
            cookie, save_cookie = self.cookie, False
            if cookie is None and os.path.exists(forum['cookie_file']):
                cookie = open(forum['cookie_file']).read()
                info(f'loaded cookie from {forum["cookie_file"]}')
                self.cookie = cookie
            for _ in range(2):
                resp, text, ok = await self.net.getData(_sub['url'], timeout=5, my_fmt='str', my_str_encoding='gb18030', headers={'Cookie': cookie} if cookie else None)
                if ok:
#-#                    info('resp %s', pcformat(resp))
                    if '用户名' in text and '密码' in text and '快捷登录' in text:
                        info('没有登录?')
                        self.cookie = None
                        cookie = await self.login(forum)
                        if cookie:
                            info(f'got new cookie: {cookie}')
                            save_cookie = True
                            continue
                        else:
                            info(f'貌似登录不成功 {forum["title"]} 终止获取帖子')
                            return
                    else:
                        pr = etree.HTMLParser()
                        tree = etree.fromstring(text, pr)
                        l_title = tree.xpath(_sub.get('postlist_title') or forum['postlist_title'])
                        # 最新发表/最新回复 有自己的板块
                        if _sub.get('postlist_group'):
                            l_group = tree.xpath(_sub['postlist_group'])
                        else:
                            l_group = [_sub['title'] for _ in range(len(l_title))]
                        l_url = tree.xpath(_sub.get('postlist_url') or forum['postlist_url'])
                        l_ctime = tree.xpath(_sub.get('postlist_ctime') or forum['postlist_ctime'])
                        l_utime = tree.xpath(_sub.get('postlist_utime') or forum['postlist_utime'])
                        for _i, (_group, _title, _url, _ctime, _utime) in enumerate(zip(l_group, l_title, l_url, l_ctime, l_utime), 1):
                            info(f'[{_group}] {_i}/{len(l_title)} {_title.replace("<", "{").replace(">", "}")} {_ctime} {_utime}\n--> {urljoin(forum["post_base_url"], _url)}')
                        break
            if save_cookie:
                open(os.path.abspath(forum['cookie_file']), 'w').write(cookie)
                info(f'saved cookie to {forum["cookie_file"]}')
#-#            break  # debug only
        info(f'{forum["title"]} 处理完毕')
        return data

    async def getPost(self, title, url):
        """获得帖子内容, 目前只取开帖内容，不取回帖内容
        """


class SisManager(DiscuzManager):
    """获取sis帖子内容
    """
    def __init__(self, conf_path='config/pn_conf.yaml', event_notify=None):
        super().__init__(conf_path, event_notify)
        self.init()
        self.cookie = None
        self.p_size = re.compile('【影片大小】\s*(?:：|:)\s*([^<]+)')

    async def login(self, forum):
        """登录操作
        """
        data = None
        ff = webdriver.Firefox()
        try:
            ff.get(forum['login_url'])
            m = re.search('loginhash=([^"]+)"', ff.page_source)
            if m:
                h = m.group(1)
                ff.find_element_by_id('username_' + h).send_keys(forum['user'])
                ff.find_element_by_id('password3_' + h).send_keys(forum['password'])
                embed()
                m = re.search("updateseccode\('([^']+)'\)", ff.page_source)
                if m:
                    s = m.group(1)
                    ff.find_element_by_id('seccodeverify_' + s).click()
            l_c = ff.get_cookies()
            data = ';'.join('{name}={value}'.format(**c) for c in l_c)
        finally:
            ff.quit()

        return data


    def get_calced_cookie(self, js_str):
        """
        执行给定的 JS 字符串，返回计算得到的 fgc cookie 值。
        :param js_str: 原始 JS 代码字符串
        :return: fgc cookie 的值 (字符串)，如果失败返回 None
        """
        
        # 1. 构建注入的 Mock 环境代码
        # 我们创建一个立即执行函数，内部定义所有缺失的对象，然后执行原始逻辑
        mock_env_js = """
        (function() {
            // --- 1. 模拟 Math.imul (兼容旧环境) ---
            if (!Math.imul) {
                Math.imul = function(a, b) {
                    var ah = (a >>> 16) & 65535;
                    var al = a & 65535;
                    var bh = (b >>> 16) & 65535;
                    var bl = b & 65535;
                    return ((al * bl) + (((ah * bl + al * bh) << 16) >>> 0)) | 0;
                };
            }

            // --- 2. 模拟 sessionStorage ---
            var _ss_store = {"fgn": 0}; // 初始化计数器为0，避免首次运行被拦截
            var sessionStorage = {
                getItem: function(k) { return _ss_store[k] || null; },
                setItem: function(k, v) { _ss_store[k] = v; },
                removeItem: function(k) { delete _ss_store[k]; }
            };

            // --- 3. 模拟 navigator ---
            var navigator = {
                cookieEnabled: true
            };

            // --- 4. 模拟 document ---
            var _mock_elem = { innerHTML: "" };
            var document = {
                getElementById: function(id) { return _mock_elem; },
                cookie: ""
            };

            // --- 5. 模拟 location (关键：用于捕获结果) ---
            var location = {
                reload: function() {
                    // 当 JS 试图刷新时，说明 cookie 已生成
                    // 抛出一个包含 cookie 值的异常，以便 Python 捕获
                    throw "JS_COOKIE_FOUND:" + document.cookie;
                }
            };

            // --- 6. 模拟 Date.now / new Date() ---
            // js2py 通常支持 Date，但为了性能和时间一致性，确保它工作正常
            // 原代码用 +new Date()，这在 js2py 中通常能正常工作
            
            // --- 7. 修改原始代码中的异步/超时逻辑 ---
            // 原始代码片段将被插入到这里。
            // 注意：我们需要替换原始的 run 函数或逻辑，使其变为同步阻塞，直到找到结果。
            
            /* ORIGINAL_JS_PLACEHOLDER */
            
        })();
        """

        # 2. 处理原始 JS 字符串
        # 原始代码是一个 IIFE (立即执行函数表达式)。
        # 我们需要提取其内部逻辑，或者简单地将其包裹在我们的 Mock 环境中。
        # 由于原代码也是 (function(){...})()，直接拼接会导致语法错误。
        # 策略：去掉原代码最外层的 (function(){ 和 })();，只保留内部逻辑。
        
        clean_js = js_str.strip()
        if clean_js.startswith("(function(){"):
            # 移除开头的 (function(){
            clean_js = clean_js[len("(function(){"):]
            # 移除结尾的 })(); 
            if clean_js.endswith("})();"):
                clean_js = clean_js[:-len("})();")]
            elif clean_js.endswith("})()"): # 有时可能没有分号
                 clean_js = clean_js[:-len("})()")]
        
        # 3. 关键修改：将异步/延时逻辑改为同步死循环
        # 原代码中的 run() 函数使用了 setTimeout 和 40ms 延迟。
        # 在 js2py 中，setTimeout 不会真正异步执行，且我们希望尽快得到结果。
        # 我们将重写 run 函数的逻辑部分，或者在注入后覆盖 run 函数。
        
        # 更简单的策略：在 mock_env_js 的占位符处，我们不仅放入清理后的代码，
        # 还要确保其中的 run 函数是同步的。
        
        # 观察原代码结构，run 函数内部有 while(T() < e) 和 setTimeout。
        # 我们可以直接在 Python 层面替换掉 run 函数的定义，或者修改清理后的 JS。
        
        # 为了保证“尽量简单”，我们采用&zwnj;**正则替换**&zwnj;或&zwnj;**字符串替换**&zwnj;来强制同步化。
        # 原代码: function run(){var e=T()+40;while(T()<e){...} setTimeout(run,0)}
        # 修改为: function run(){ while(true) { ... if(found) { location.reload(); } } }
        
        # 由于混淆代码结构可能变化，最稳妥的方式是：
        # 在 Mock 环境中，先定义好所有对象，然后执行清理后的 JS。
        # 但是，清理后的 JS 依然包含 setTimeout。
        
        # &zwnj;**终极简单方案**&zwnj;：
        # 不解析内部结构，而是利用 js2py 的全局上下文。
        # 我们将 Mock 对象挂载到全局，然后执行 JS。
        # 但 js2py.eval_js 每次都是独立上下文。
        
        # 让我们重新构造完整的可执行 JS 字符串：
        
        final_js_code = mock_env_js.replace("/* ORIGINAL_JS_PLACEHOLDER */", clean_js)
        
        # 此时，final_js_code 中仍然包含原始的 run 函数，它会调用 setTimeout。
        # js2py 不支持 setTimeout。这会导致错误或无限等待。
        # 因此，我们必须修改传入的 js_str 中的 run 函数逻辑，或者在注入前修补它。
        
        # 修补策略：将 setTimeout(run, 0) 替换为直接递归调用 run()，并移除时间限制循环，
        # 或者更简单地，在 JS 执行前，我们手动覆盖 run 函数？不行，因为 run 是在内部定义的。
        
        # 最好的办法是：在 clean_js 中，将 setTimeout(run,0) 替换为 run()。
        # 并且为了防止死循环导致 Python 卡死太久，我们可以保留内层的 for 循环，
        # 但移除 T() 的时间检查，让它一直算直到找到为止。
        
        # 由于正则替换复杂且易错，这里提供一个针对该特定 JS 结构的稳健替换：
        # 原代码特征：setTimeout(run,0)
        patched_js = clean_js.replace("setTimeout(run,0)", "run()")
        
        # 进一步优化：原代码 while(T()<e) 限制了每次只算 40ms。
        # 在 Python 中这太慢了。我们把它改成 while(true) 或者去掉时间检查，
        # 只要找到就 break (通过 location.reload 抛出异常)。
        # 查找: while(T()<e){
        # 替换为: while(true){
        # 注意：这可能改变行为，但对于暴力破解 nonce 来说，结果是一样的，只是更快。
        patched_js = patched_js.replace("while(T()<e){", "while(true){")
        
        # 还需要移除 var e=T()+40; 这一行，因为它不再需要了，或者留着也没事。
        
        final_executable_js = mock_env_js.replace("/* ORIGINAL_JS_PLACEHOLDER */", patched_js)

        try:
            # 执行 JS
            js2py.eval_js(final_executable_js)
        except Exception as e:
            error_msg = str(e)
            # 检查是否是我们抛出的特定异常
            if "JS_COOKIE_FOUND:" in error_msg:
                # 提取 cookie 字符串
                # 格式: "fgc=xxxx.xxxx.xxxx.xxxx; path=/; ..."
                full_cookie_str = error_msg.split("JS_COOKIE_FOUND:")[1].strip()
                
                # 用户只需要 fgc 的值，即 "fgc=" 之后，第一个 ";" 之前的部分
                if full_cookie_str.startswith("fgc="):
                    val_part = full_cookie_str.split(";")[0] # 取 "fgc=..."
                    return val_part # 返回 "fgc=1796701206.12.60d8cdff5a20716035f4.12345"
                    
        return None


    async def getPostList(self, forum, loop):
        """获得帖子列表
        """
        global cached_js_check
        data = None
        #up = urlparse(forum['login_url'])
        #domain = f'http://{up.hostname}/'
        #debug('domain=%s', domain)
        RedisManager.setCfg(self.conf_path, loop)
        rds = await RedisManager.getConn('sis')
        db = SisDB(self.conf_path)
        p_js = re.compile('<script>(.+?)</script>', re.DOTALL | re.IGNORECASE | re.MULTILINE | re.UNICODE)
#-#        resp, aes_js, ok = await self.net.getData(forum['cookie_init_url'] + 'aes.min.js', my_fmt='str')
#-#        if not ok:
#-#            return data
#-#        embed()
        debug(f'fetching {forum["title"]} ...')
        cookie, _ = self.cookie, False
        for _sub in forum['subforum']:
            if not _sub['enabled']:
                continue
#-#            debug('fetching sub forum %s\n%s ...', _sub['title'], _sub['url'])
            if cookie is None and os.path.exists(forum['cookie_file']):
                cookie = open(forum['cookie_file']).read()
                info(f'loaded cookie from {forum["cookie_file"]}')
                self.cookie = cookie
            #if False:
            #if cookie is None:
            #    cookie = json.dumps({'CeRaHigh1': 'e5015f46e9b2ab6a9c77c26c6c624aa8'})
            for _page in count(1):
                for _i in range(2):
                    info(f'fetching {forum["title"]} {_sub["title"]} page {_page} {"again" if _i == 1 else ""} ...')
                    url = _sub['url'].format(page=_page)
                    resp, text, ok = await self.net.getData(url, timeout=5, my_fmt='str', my_str_encoding='utf8', headers={'Cookie': cookie or cached_js_check} if cookie or cached_js_check else None, my_retry=2)
                    if ok:
                        if len(text) > 2000:
                            break
                        elif _i == 0:
                            debug('need process js ?')
                            m = p_js.search(text)
                            if m:
                                js = m.group(1)
                                debug(f'orig js={js.replace("<", chr(92) + "<")}')
#-#                                idx = js.find('document.cookie')
#-#                                js = js[:idx]
#-#                                js += 'function KKK(a,b,c){s="CeRaHigh1="+toHex(slowAES.decrypt(c,2,a,b));return s}KKK(a,b,c);'
#-#                                debug(f'js={js.replace("<", chr(92) + "<")}')
# #                                x = js2py.eval_js(aes_js + '\n' + js)
# #                                debug(f'eval js got: {x}')
                                #_k, _v = x.split('=', 1)
                                #cookie = json.dumps({_k: _v})
# #                                cookie = x + '; path=/'
# #                                cached_js_check = cookie
# #                                url += '&d=1'
                                s_cookie = self.get_calced_cookie(js)
                                debug(f's_cookie={s_cookie}')
                                cached_js_check = s_cookie
                                url += '&d=1'
                            continue
                        else:
                            debug(f'try js failed')
                            break
                    else:
                        break
                if ok:
                    #debug('---%s', resp.cookies)
#-#                    info('resp %s', pcformat(resp))
                    #info(f'resp text len {len(text)}')
                    pr = etree.HTMLParser()
                    tree = etree.fromstring(text, pr)
                    l_title = tree.xpath(_sub.get('postlist_title') or forum['postlist_title'])
                    if not l_title:
                        break
                    l_type = tree.xpath(_sub.get('postlist_type') or forum['postlist_type'])
#-#                        info(f'{len(l_title)}\n{l_title}')
                    l_url = tree.xpath(_sub.get('postlist_url') or forum['postlist_url'])
                    l_ctime = tree.xpath(_sub.get('postlist_ctime') or forum['postlist_ctime'])
                    l_utime = tree.xpath(_sub.get('postlist_utime') or forum['postlist_utime'])
#-#                    info(f'{len(l_title)} {len(l_url)} {len(l_ctime)} {len(l_utime)}')
                    for _i, (_group, _title, _type, _url, _ctime, _utime) in enumerate(zip(repeat(_sub['title'], len(l_title)), l_title, l_type, l_url, l_ctime, l_utime), 1):
                        # check cache
                        tid = parse_qs(urlsplit(_url).query).get('tid', [None, ])[0]
                        if await rds.checkCounting(f'tid{tid}', 3600):
#-#                            warn(f'already fetched tid {tid}')
                            continue
                        # check db
                        if db.existsRecord(tid):
#-#                            warn(f'already in db, tid={tid}')
                            continue

                        if _type not in _sub.get('ignore_type', []):
                            _upper_title = _title.upper()
                            for _keyword in _sub.get('ignore_keyword', []):
                                if _upper_title.find(_keyword.upper()) != -1:
#-#                                    warn(f'SKIP keyword {_keyword} for {_title}')
                                    break
                            else:
#-#                                info(f'[{_type}] {_i}/{len(l_title)} {_title} {_ctime} {_utime}\n\t--> {urljoin(forum["post_base_url"], _url)}\n\n')
                                try:
                                    _content, _attach_size, _img_list, _attach_info = await self.getPost(_title, _url, forum, _sub, cookie)
                                    if _attach_info:
                                        _aid = parse_qs(urlsplit(_attach_info[1]).query).get('aid', [None, 0])[0]
                                    if _content and _aid:
                                        info(f'\n[{_type}] {_i}/{len(l_title)} {_title.replace("<", "{").replace(">", "}")} {_ctime} {_utime}\n\t--> {urljoin(forum["post_base_url"], _url)}\n\t {pcformat(_img_list)}\n\t {_attach_size} {_attach_info}\n\n')
                                        db.createRecord(tid=tid, url=_url, title=_title, img_url=json.dumps(_img_list), name=_attach_info[0], size=_attach_size, aid=_aid)
                                except Exception as e:
                                    #-# excep(f'got except title: {_title.replace("<", "{").replace(">", "}")}')
                                    warn(f'got except while processing {_title.replace("<", "{").replace(">", "}")}, e: {e}')
#-#                        else:
#-#                            warn(f'SKIP type {_type} for {_title}')
                else:
                    info(f'no ok')
                    break

#-#        RedisManager.info('sis')
        await RedisManager.releaseConn(rds, 'sis')
#-#        RedisManager.info('sis')
        info(f'{forum["title"]} 处理完毕')
        return data

    async def getPost(self, title, url, forum_cfg, subforum_cfg, cookie):
        """获得帖子内容, 目前只取开帖内容，不取回帖内容
        """
        resp, text, ok = await self.net.getData(urljoin(forum_cfg['post_base_url'], url), timeout=5, my_fmt='str', my_str_encoding='utf8', headers={'Cookie': cookie} if cookie else None)
        content, attach_size, image_list, attach_info = None, 'Unknown', None, None
        if ok:
            pr = etree.HTMLParser()
            tree = etree.fromstring(text, pr)
#-#            info(f'{etree.tounicode(tree)}')
#-#            info(f'{subforum_cfg.get("post_content")} {forum_cfg["post_content"]}')
            post_content = tree.xpath(subforum_cfg.get('post_content') or forum_cfg['post_content'])
            if post_content:
                post_content = post_content[0]
#-#                info(f'{etree.tounicode(content)}')
                content = etree.tounicode(post_content)
                m = self.p_size.search(content)
                if m:
                    attach_size = m.group(1).strip()
#-#                embed()
                    attachlist_title = post_content.xpath(forum_cfg['post_attachlist_title'])[0]
                    attachlist_url = post_content.xpath(forum_cfg['post_attachlist_url'])[0]
                    attach_info = (attachlist_title, urljoin(forum_cfg["post_base_url"], attachlist_url))
                    image_list = post_content.xpath('.//img[starts-with(@src, "http")]/@src')
#-#                info(f'{pcformat(image_list)}\n{attach_info}')
            elif '无权' in etree.tounicode(tree):
                info(f'无权查看 {title} {url}')
        return content, attach_size, image_list, attach_info


class ClManager(DiscuzManager):
    """获取caoliu帖子内容
    """
    def __init__(self, conf_path='config/pn_conf.yaml', event_notify=None):
        super().__init__(conf_path, event_notify)
        self.init()
        self.cookie = None
        self.p_size = re.compile('【影片大小】\s*(?:：|:)\s*([^<]+)')

    async def login(self, forum):
        """登录操作
        """
        data = None
        ff = webdriver.Firefox()
        try:
            ff.get(forum['login_url'])
            m = re.search('loginhash=([^"]+)"', ff.page_source)
            if m:
                h = m.group(1)
                ff.find_element_by_id('username_' + h).send_keys(forum['user'])
                ff.find_element_by_id('password3_' + h).send_keys(forum['password'])
                embed()
                m = re.search("updateseccode\('([^']+)'\)", ff.page_source)
                if m:
                    s = m.group(1)
                    ff.find_element_by_id('seccodeverify_' + s).click()
            l_c = ff.get_cookies()
            data = ';'.join('{name}={value}'.format(**c) for c in l_c)
        finally:
            ff.quit()

        return data

    async def getPostList(self, forum, loop):
        """获得帖子列表
        """
        global cached_js_check
        data = None
        #up = urlparse(forum['login_url'])
        #domain = f'http://{up.hostname}/'
        #debug('domain=%s', domain)
        RedisManager.setCfg(self.conf_path, loop)
        rds = await RedisManager.getConn('cl')
        db = ClDB(self.conf_path)
        debug(f'fetching {forum["title"]} ...')
        cookie, _ = self.cookie, False
        for _sub in forum['subforum']:
            if not _sub['enabled']:
                continue
#-#            debug('fetching sub forum %s\n%s ...', _sub['title'], _sub['url'])
            if cookie is None and os.path.exists(forum['cookie_file']):
                cookie = open(forum['cookie_file']).read()
                info(f'loaded cookie from {forum["cookie_file"]}')
                self.cookie = cookie
            for _page in count(1):
                got_new = False
                for _i in range(2):
                    info(f'fetching {forum["title"]} {_sub["title"]} page {_page} {"again" if _i == 1 else ""} ...')
                    url = _sub['url'].format(page=_page)
# #                    debug(f'{url=}')
                    resp, text, ok = await self.net.getData(url, timeout=5, my_fmt='str', my_str_encoding='utf8', headers={'Cookie': cookie or cached_js_check} if cookie or cached_js_check else None, my_retry=2)
                    if ok:
                        if len(text) > 2000:
                            break
                        elif _i == 0:
                            debug('need process js ?')
                            debug(f'text={text.replace("<", "{").replace(">", "}")}')
                            # cookie = 'ismob=0; expires=06 Feb 2030 04:10:37 GMT; path=/'
                            cookie = 'ismob=0; 227c9_lastvisit=0%091744172326%09%2Fthread0806.php%3Ffid%3D4%26search%3Dtoday;'  # 从浏览器导出cookie放到这里
                            cached_js_check = cookie
                            self.cookie = cookie
                            continue
                        else:
                            debug(f'try js failed')
                            break
                    else:
                        break
                if ok:
                    #debug('---%s', resp.cookies)
#-#                    info('resp %s', pcformat(resp))
# #                    info(f'resp text len {len(text)}')
# #                    open(f'/tmp/t{_sub["title"]}.txt', 'w').write(text)
                    pr = etree.HTMLParser()
                    tree = etree.fromstring(text, pr)
                    l_title = tree.xpath(_sub.get('postlist_title') or forum['postlist_title'])
                    if not l_title:
                        debug(f'no l_title !!!')
# #                        if _sub['title'] == '亚无原':
# #                            embed()
                        break
# #                    debug(f'got {len(l_title)} title')
                    l_url = tree.xpath(_sub.get('postlist_url') or forum['postlist_url'])
# #                    debug(f'got {len(l_url)} url')
                    l_tid = tree.xpath(_sub.get('postlist_tid') or forum['postlist_tid'])
                    l_ctime = tree.xpath(_sub.get('postlist_ctime') or forum['postlist_ctime'])
# #                    debug(f'got {len(l_ctime)} ctime')
# #                    info(f'{len(l_title)} {len(l_url)} {len(l_ctime)}')
                    for _i, (_group, _title, _url, _tid, _ctime) in enumerate(zip(repeat(_sub['title'], len(l_title)), l_title, l_url, l_tid, l_ctime,), 1):
                        # check cache
                        tid = _tid[1:]
                        _ctime = _ctime[:-1]
# #                        debug(f'got {_title=} {tid=} {_url=} {_ctime=}')
                        if await rds.checkCounting(f'tid{tid}', 3600):
# #                            warn(f'already fetched tid {tid}')
                            continue
                        # check db
                        if db.existsRecord(tid):
#-#                            warn(f'already in db, tid={tid}')
                            continue

                        _upper_title = _title.upper()
                        for _keyword in _sub.get('ignore_keyword', []):
                            if _upper_title.find(_keyword.upper()) != -1:
#-#                                    warn(f'SKIP keyword {_keyword} for {_title}')
                                break
                        else:
                            debug(f'{_i}/{len(l_title)} {_title.replace("<", "{").replace(">", "}")} {_ctime}\n\t--> {urljoin(forum["post_base_url"], _url)}\n\n')
                            got_new = True
                            await asyncio.sleep(randint(5, 9))  # 看看是否能避免反复要求登录
                            try:
                                for _retry in range(2):
                                    _content, _attach_size, _img_list, _attach_info = await self.getPost(_title, _url, forum, _sub, cookie)
                                    if _content is None:
                                        if _retry == 0:
                                            debug(f'to try again ...')
                                            cookie = 'ismob=0; expires=06 Feb 2030 04:10:37 GMT; path=/'
                                            cached_js_check = cookie
                                            self.cookie = cookie
                                            continue
                                    elif _content and _attach_info and _attach_info[0] and _attach_info[1]:
                                        info(f'\n{_i}/{len(l_title)} {_title.replace("<", "{").replace(">", "}")} {_ctime}\n\t--> {urljoin(forum["post_base_url"], _url)}\n\t {pcformat(_img_list)}\n\t {_attach_size} {_attach_info}\n\n')
                                        db.createRecord(tid=tid, url=_url, title=_title, img_url=json.dumps(_img_list), name=_attach_info[0], size=_attach_size, download_url=_attach_info[1])
                                        break
                            except Exception:
                                excep(f'got except title: {_title.replace("<", "{").replace(">", "}")}')
                else:
                    info(f'no ok')
                    break
                if not got_new:
                    break
                if _page >= 1:
                    debug(f'page number >= {_page}, break')
                    break

#-#        RedisManager.info('cl')
        await RedisManager.releaseConn(rds, 'cl')
#-#        RedisManager.info('cl')
        info(f'{forum["title"]} 处理完毕')
        return data

    async def getPost(self, title, url, forum_cfg, subforum_cfg, cookie):
        """获得帖子内容, 目前只取开帖内容，不取回帖内容
        """
        resp, text, ok = await self.net.getData(urljoin(forum_cfg['post_base_url'], url), timeout=5, my_fmt='str', my_str_encoding='utf8', headers={'Cookie': cookie} if cookie else None, my_retry=2)
        content, attach_size, image_list, attach_info = None, 'Unknown', [], None
        if ok:
            pr = etree.HTMLParser()
            tree = etree.fromstring(text, pr)
#-#            info(f'{etree.tounicode(tree)}')
#-#            info(f'{subforum_cfg.get("post_content")} {forum_cfg["post_content"]}')
            post_content = tree.xpath(subforum_cfg.get('post_content') or forum_cfg['post_content'])
            if post_content:
                post_content = post_content[0]
#-#                info(f'{etree.tounicode(content)}')
                content = etree.tounicode(post_content)
                m = self.p_size.search(content)
                if m:
                    attach_size = m.group(1).strip()
#-#                embed()
                attachlist_title = ''
                attachlist_url = ''
                for _url in reversed(post_content.xpath(forum_cfg['post_attachlist_url'])):
                    attachlist_url = _url
                    if _url.find('link.php') != -1:
                        attachlist_title = 'unknown'
                        break
                if not attachlist_url:
                    for _title in reversed(post_content.xpath(forum_cfg['post_attachlist_title'])):
                        if _title.find('email') != -1:
                            continue
                        attachlist_title = _title
                        if _title.find('link.php') != -1:
                            break
                        if _title.find('http') == -1:
                            break
                attach_info = (attachlist_title, attachlist_url)
                img_list = post_content.xpath('//div[@class="t t2"]//tr[@class="tr1 do_not_catch"]//div[@class="tpc_content do_not_catch" and @id="conttpc"]//img/@ess-data')
                img1_list = post_content.xpath('//div[@class="t t2"]//tr[@class="tr1 do_not_catch"]//div[@class="tpc_content do_not_catch" and @id="conttpc"]//img/@data-link')
                for _i, _x in enumerate(img_list):
                    if _x.startswith('https://img.blr844.com/images/20') and _x.endswith('.th.jpg'):
# #                        debug(f'{_x} => {_x.replace(".th.jpg", ".jpg")}')
                        _x = _x.replace('.th.jpg', '.jpg')
                    elif _x.find('.imagetwist.com/th/') != -1 and _x.endswith('.jpg'):
                        _x = _x.replace('/th/', '/i/')
                        if _i < len(img1_list) and img1_list[_i].endswith('.jpeg'):
                            _x = _x.replace('.jpg', '.jpeg')
                    if _x.find('https://23img.com/i/2026/11/08/sihcam.png') == -1 and _x.find('51688.cc') == -1 and _x.find('/ads/') == -1 and _x.find('slong') == -1 and _x.find('https://gdbco.xyz/wp-content/uploads/2021/06/202307061344259.gif') == -1 and _x.find('https://img.blr844.com/images/2023/09/15/760x90---1.jpg') == -1 and _x.find('http://atpdxx.xyz/upload/avupload/ky/960x250_2018.gif') == -1:
                        image_list.append(_x)
#-#                info(f'{pcformat(image_list)}\n{attach_info}')

                if not image_list:
                    warn(f'image not found in {title.replace("<", "{").replace(">", "}")} {url}')
            elif '无权' in etree.tounicode(tree):
                info(f'无权查看 {title.replace("<", "{").replace(">", "}")} {url}')
            else:
                warn(f'获取帖子内容失败 {title.replace("<", "{").replace(">", "}")} {url} size={len(text)} {text.replace("<", "{").replace(">", "}") if len(text) < 200 else ""}')
        else:
            debug(f'fetch failed for {url=}')
        return content, attach_size, image_list, attach_info


async def main():
# #        dz = DiscuzManager()
    #dz = QiLanManager()
    dz = SisManager()
# #    dz = ClManager()
    conf = getConf('config/pn_conf.yaml', root_key='discuz')
    for _forum in conf['forum']:
        #if _forum['title'] == '栖兰小筑':
        #    x = await dz.getPostList(_forum, loop)
        #    info(pcformat(x))
        #    break
        if _forum['title'] == 'sis':
            x = await dz.getPostList(_forum, loop)
            info(pcformat(x))
            break
#-#        if _forum['title'] == 'cl':
#-#            x = await dz.getPostList(_forum, loop)
#-#            info(pcformat(x))
#-#            break
    await dz.clean()


async def test():
    dz = ClManager()
    await dz.clean()


if __name__ == '__main__':
    loop = asyncio.get_event_loop()
    try:
        x = loop.run_until_complete(main())
# #        x = loop.run_until_complete(test())
        info(pcformat(x))
    except KeyboardInterrupt:
        info('cancel on KeyboardInterrupt..')
#-#        task.cancel()
        loop.run_forever()
#-#        task.exception()
    finally:
        loop.stop()

