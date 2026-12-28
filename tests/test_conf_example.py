import ast
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import warnings
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CONF_PATH = REPO_ROOT / 'config' / 'pn_conf.yaml.example'
FILTER_CONF_PATH = REPO_ROOT / 'config' / 'pn_filter.yaml'
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _noop(*args, **kwargs):
    return None


def _import_conf_lib():
    """导入 applib.conf_lib；若最小测试环境未安装 loguru/colorlog，仅在内存中 stub applib.log_lib。"""
    try:
        import applib.conf_lib as conf_lib
        return conf_lib
    except ModuleNotFoundError as exc:
        if exc.name not in {'colorlog', 'loguru'}:
            raise
        fake_log_mod = types.ModuleType('applib.log_lib')
        fake_log_mod.app_log = types.SimpleNamespace(
            info=_noop,
            debug=_noop,
            warning=_noop,
            error=_noop,
            exception=_noop,
        )
        with mock.patch.dict(sys.modules, {'applib.log_lib': fake_log_mod}):
            sys.modules.pop('applib.conf_lib', None)
            import applib.conf_lib as conf_lib
        return conf_lib


def _collect_source_root_keys():
    """使用 AST 静态收集 pn.py 与 applib/*.py 中 getConf(..., root_key='...') 的常量 root_key。"""
    py_files = [REPO_ROOT / 'pn.py'] + sorted((REPO_ROOT / 'applib').glob('*.py'))
    root_keys = set()
    for path in py_files:
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = None
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name != 'getConf':
                continue
            for kw in node.keywords:
                if kw.arg == 'root_key' and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    root_keys.add(kw.value.value)
    return root_keys


def _is_valid_port(value):
    return type(value) is int and 1 <= value <= 65535


class TestPnConfExample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conf_lib = _import_conf_lib()

    def tearDown(self):
        # 避免跨用例残留临时路径缓存
        for key in list(self.conf_lib._cache_conf.keys()):
            if key not in {str(EXAMPLE_CONF_PATH.resolve()), str(FILTER_CONF_PATH.resolve())}:
                self.conf_lib._cache_conf.pop(key, None)

    def test_example_loads_with_safe_load_and_get_conf(self):
        with open(EXAMPLE_CONF_PATH, 'r', encoding='utf-8') as f:
            safe_data = yaml.safe_load(f)
        self.assertIsInstance(safe_data, dict)
        self.assertGreater(len(safe_data), 0)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always', ResourceWarning)
            loaded = self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
        resource_warnings = [w for w in caught if issubclass(w.category, ResourceWarning)]
        self.assertEqual(resource_warnings, [])
        self.assertEqual(loaded, safe_data)

    def test_example_covers_all_source_root_keys_and_required_fields(self):
        conf = self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
        source_root_keys = _collect_source_root_keys()
        expected_root_keys = {
            'proc_title',
            'only_check_connection',
            'prom_notify',
            'redis',
            'cache',
            'net',
            'filter',
            'db',
            'orm',
            'remote_manager',
            'audio',
            't2s',
            'coupon',
            'itchat',
            'wework',
            'discuz',
            'sis_server',
            'transmission',
        }
        self.assertTrue(source_root_keys.issubset(conf.keys()), f'缺少源码 root_key: {source_root_keys - set(conf.keys())}')
        self.assertTrue(expected_root_keys.issubset(conf.keys()), f'缺少预期顶层段: {expected_root_keys - set(conf.keys())}')

        # 顶层与 prom_notify（pn.py）
        self.assertIsInstance(conf['proc_title'], str)
        self.assertIs(conf['only_check_connection'], False)
        pn = conf['prom_notify']
        for key in ('progress_file', 'interval', 'slience', 'ignore_high_price', 'enable_coupon', 'enable_wx', 'enable_wework'):
            self.assertIn(key, pn)
        self.assertIsInstance(pn['progress_file'], str)
        self.assertIsInstance(pn['interval'], (int, float))
        self.assertIs(pn['slience'], True)
        self.assertIsInstance(pn['ignore_high_price'], (int, float))
        self.assertIs(pn['enable_coupon'], False)
        self.assertIs(pn['enable_wx'], False)
        self.assertIs(pn['enable_wework'], False)

        # redis 与 cache
        redis_conf = conf['redis']
        self.assertIsInstance(redis_conf['host'], str)
        self.assertTrue(_is_valid_port(redis_conf['port']))
        self.assertIs(type(redis_conf['db']), int)
        self.assertTrue(redis_conf['password'] is None or isinstance(redis_conf['password'], str))

        cache_conf = conf['cache']
        for name in ('default', 'sis', 'cl'):
            self.assertIn(name, cache_conf)
            item = cache_conf[name]
            self.assertIsInstance(item['host'], str)
            self.assertTrue(_is_valid_port(item['port']))
            self.assertIs(type(item['db']), int)
            self.assertTrue(item['password'] is None or isinstance(item['password'], str))

        # net 与 filter
        self.assertIsInstance(conf['net']['user_agent'], str)
        flt = conf['filter']
        for key in ('filter_path', 'jieba_userdict_path', 'jieba_tmp_dir', 'jieba_strip_word'):
            self.assertIn(key, flt)
            self.assertIsInstance(flt[key], str)
        self.assertTrue((REPO_ROOT / flt['filter_path']).is_file())
        self.assertTrue((REPO_ROOT / flt['jieba_userdict_path']).is_file())

        # db 与 orm
        self.assertEqual(conf['db']['type'], 'sqlite')
        self.assertIsInstance(conf['db']['path'], str)

        orm = conf['orm']
        self.assertIsInstance(orm['conn_str'], str)
        self.assertIsInstance(orm['echo'], bool)
        for name in ('sis', 'cl'):
            self.assertIn(name, orm)
            self.assertIsInstance(orm[name]['conn_str'], str)
            self.assertIsInstance(orm[name]['echo'], bool)

        # remote_manager / audio / t2s
        rm = conf['remote_manager']
        self.assertTrue(_is_valid_port(rm['custom_manager_port']))
        self.assertIsInstance(rm['custom_manager_authkey'], str)

        audio = conf['audio']
        self.assertIsInstance(audio['target'], str)
        self.assertIsInstance(audio['use_custom_manager'], bool)
        self.assertTrue(_is_valid_port(audio['custom_manager_port']))
        self.assertIsInstance(audio['custom_manager_authkey'], str)

        t2s = conf['t2s']
        for key in ('user_agent', 'baidu_api_key', 'baidu_secret_key', 'username', 'password', 'appid', 'workdir'):
            self.assertIn(key, t2s)
            self.assertIsInstance(t2s[key], str)

        # coupon / itchat / wework
        coupon = conf['coupon']
        for key in ('jd_user', 'jd_password', 'geckodriver', 'cookie_dir'):
            self.assertIn(key, coupon)
            self.assertIsInstance(coupon[key], str)

        itchat = conf['itchat']
        self.assertIsInstance(itchat['attachment_dir'], str)
        self.assertIsInstance(itchat['use_custom_manager'], bool)
        self.assertTrue(_is_valid_port(itchat['custom_manager_port']))
        self.assertIsInstance(itchat['custom_manager_authkey'], str)
        self.assertIsInstance(itchat['debug'], bool)

        wework = conf['wework']
        self.assertIsInstance(wework['corp_id'], str)
        self.assertIs(type(wework['agentid']), int)
        self.assertIsInstance(wework['secret'], str)
        self.assertIsInstance(wework['touser'], str)

        # discuz（sis 与 cl）
        discuz = conf['discuz']
        self.assertIsInstance(discuz['geckodriver'], str)
        self.assertIsInstance(discuz['forum'], list)
        forums = {f['title']: f for f in discuz['forum']}
        self.assertIn('sis', forums)
        self.assertIn('cl', forums)
        sis_common = (
            'title', 'enabled', 'mgr', 'login_url', 'user', 'password', 'cookie_file',
            'post_base_url', 'postlist_title', 'postlist_type', 'postlist_url',
            'postlist_ctime', 'postlist_utime', 'post_content',
            'post_attachlist_title', 'post_attachlist_url', 'subforum',
        )
        cl_common = (
            'title', 'enabled', 'mgr', 'login_url', 'user', 'password', 'cookie_file',
            'post_base_url', 'postlist_title', 'postlist_tid', 'postlist_url',
            'postlist_ctime', 'post_content', 'post_attachlist_title',
            'post_attachlist_url', 'subforum',
        )
        for key in sis_common:
            self.assertIn(key, forums['sis'])
        for key in cl_common:
            self.assertIn(key, forums['cl'])
        for forum in forums.values():
            self.assertIs(forum['enabled'], False)
            self.assertIsInstance(forum['subforum'], list)
            self.assertGreater(len(forum['subforum']), 0)
            for sub in forum['subforum']:
                self.assertIn('title', sub)
                self.assertIs(sub['enabled'], False)
                self.assertIsInstance(sub['url'], str)

        # sis_server / transmission
        sis_srv = conf['sis_server']
        self.assertIsInstance(sis_srv['host'], str)
        self.assertTrue(_is_valid_port(sis_srv['port']))
        self.assertIsInstance(sis_srv['auth'], str)
        self.assertIsInstance(sis_srv['proxy'], str)

        tr = conf['transmission']
        self.assertIsInstance(tr['host'], str)
        self.assertTrue(_is_valid_port(tr['port']))
        self.assertIsInstance(tr['user'], str)
        self.assertIsInstance(tr['auth'], str)

    def test_existing_pn_filter_yaml_loads_with_get_conf(self):
        filter_conf = self.conf_lib.getConf(str(FILTER_CONF_PATH), force_reload=True)
        self.assertIsInstance(filter_conf, dict)
        for key in ('l_concern', 'l_include_coupon', 'l_exclude_coupon', 'l_include_jr_coupon', 'l_exclude_jr_coupon'):
            self.assertIn(key, filter_conf)

    def test_missing_pn_conf_raises_helpful_file_not_found(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, 'pn_conf.yaml')
            expected_abs = os.path.abspath(missing_path)
            with self.assertRaises(FileNotFoundError) as ctx:
                self.conf_lib.getConf(missing_path)
            msg = str(ctx.exception)
            self.assertIn(expected_abs, msg)
            self.assertIn('config/pn_conf.yaml.example', msg)
            self.assertIn('config/pn_conf.yaml', msg)

    def test_missing_other_conf_does_not_suggest_pn_conf_example(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, 'pn_filter.yaml')
            expected_abs = os.path.abspath(missing_path)
            with self.assertRaises(FileNotFoundError) as ctx:
                self.conf_lib.getConf(missing_path)
            msg = str(ctx.exception)
            self.assertIn(expected_abs, msg)
            self.assertNotIn('pn_conf.yaml.example', msg)
            self.assertNotIn('pn_conf.yaml', msg)

    def test_placeholder_and_blank_authkey_emit_security_warning(self):
        example_text = EXAMPLE_CONF_PATH.read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1) 直接复制模板为 pn_conf.yaml，公开占位 authkey 应触发安全警告
            copied_conf = Path(tmpdir) / 'pn_conf.yaml'
            copied_conf.write_text(example_text, encoding='utf-8')
            with mock.patch.object(self.conf_lib, 'warn') as mock_warn:
                self.conf_lib.getConf(str(copied_conf), force_reload=True)
            mock_warn.assert_called_once()
            warn_msg = mock_warn.call_args[0][0]
            self.assertIn('remote_manager.custom_manager_authkey', warn_msg)
            self.assertIn('audio.custom_manager_authkey', warn_msg)
            self.assertIn('itchat.custom_manager_authkey', warn_msg)

            # 2) 空白或历史占位 authkey 也应触发安全警告
            blank_conf = Path(tmpdir) / 'pn_conf_blank.yaml'
            blank_conf.write_text(
                'remote_manager:\n  custom_manager_authkey: "   "\n'
                'audio:\n  custom_manager_authkey: "YOUR_AUDIO_MANAGER_AUTHKEY"\n'
                'itchat:\n  custom_manager_authkey: null\n',
                encoding='utf-8',
            )
            with mock.patch.object(self.conf_lib, 'warn') as mock_warn:
                self.conf_lib.getConf(str(blank_conf), force_reload=True)
            mock_warn.assert_called_once()
            blank_msg = mock_warn.call_args[0][0]
            self.assertIn('remote_manager.custom_manager_authkey', blank_msg)
            self.assertIn('audio.custom_manager_authkey', blank_msg)
            self.assertIn('itchat.custom_manager_authkey', blank_msg)

            # 3) 替换为高熵随机值后不应再告警
            safe_data = yaml.safe_load(example_text)
            strong_key = secrets.token_urlsafe(32)
            safe_data['remote_manager']['custom_manager_authkey'] = strong_key
            safe_data['audio']['custom_manager_authkey'] = strong_key
            safe_data['itchat']['custom_manager_authkey'] = strong_key
            safe_conf = Path(tmpdir) / 'pn_conf_safe.yaml'
            safe_conf.write_text(yaml.safe_dump(safe_data, allow_unicode=True), encoding='utf-8')
            with mock.patch.object(self.conf_lib, 'warn') as mock_warn:
                self.conf_lib.getConf(str(safe_conf), force_reload=True)
            mock_warn.assert_not_called()

        # 4) 加载 .example 模板本身与 pn_filter.yaml 不应触发安全警告
        with mock.patch.object(self.conf_lib, 'warn') as mock_warn:
            self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
            self.conf_lib.getConf(str(FILTER_CONF_PATH), force_reload=True)
        mock_warn.assert_not_called()

    def test_example_orm_forum_db_matches_main_conn_str(self):
        conf = self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
        orm = conf['orm']
        self.assertEqual(orm['sis']['conn_str'], orm['conn_str'])
        self.assertEqual(orm['cl']['conn_str'], orm['conn_str'])

    def test_example_discuz_ignore_keyword_non_empty_and_safe_regex(self):
        conf = self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
        sample_title = '普通测试帖子标题 Normal Forum Post 2026'
        for forum in conf['discuz']['forum']:
            for sub in forum['subforum']:
                self.assertIn('ignore_keyword', sub)
                keywords = sub['ignore_keyword']
                self.assertIsInstance(keywords, list)
                self.assertGreater(len(keywords), 0, f'{forum["title"]}/{sub["title"]} ignore_keyword 不可为空列表')
                for word in keywords:
                    self.assertIsInstance(word, str)
                    self.assertNotEqual(word.strip(), '')
                pattern = re.compile('|'.join(re.escape(w).upper() for w in keywords))
                self.assertNotEqual(pattern.pattern, '')
                self.assertIsNone(pattern.search(sample_title.upper()))

    def test_example_cookie_paths_not_in_unignored_config_dir(self):
        conf = self.conf_lib.getConf(str(EXAMPLE_CONF_PATH), force_reload=True)
        config_dir = (REPO_ROOT / 'config').resolve()
        cookie_paths = [conf['coupon']['cookie_dir']]
        cookie_paths.extend(forum['cookie_file'] for forum in conf['discuz']['forum'])

        check_ignore_targets = []
        for raw_path in cookie_paths:
            path_obj = Path(raw_path)
            resolved = path_obj.resolve() if path_obj.is_absolute() else (REPO_ROOT / path_obj).resolve()
            self.assertNotEqual(resolved, config_dir)
            self.assertNotIn(config_dir, resolved.parents, f'Cookie 路径不应位于 config/ 目录内: {raw_path}')
            try:
                rel = resolved.relative_to(REPO_ROOT.resolve())
            except ValueError:
                continue
            rel_posix = rel.as_posix()
            check_ignore_targets.append(rel_posix)
            if raw_path == conf['coupon']['cookie_dir']:
                check_ignore_targets.append(f'{rel_posix}/plogin.m.jd.com.cookie.pkl')
                check_ignore_targets.append(f'{rel_posix}/passport.jd.com.cookie.pkl')

        if check_ignore_targets and shutil.which('git') and (REPO_ROOT / '.git').exists():
            for target in check_ignore_targets:
                res = subprocess.run(
                    ['git', 'check-ignore', '-q', target],
                    cwd=str(REPO_ROOT),
                    capture_output=True,
                )
                self.assertEqual(res.returncode, 0, f'仓内 Cookie 路径未被 .gitignore 忽略: {target}')

    def test_cache_root_key_and_force_reload_behavior(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            conf_path = Path(tmpdir) / 'temp_conf.yaml'
            conf_path.write_text('section:\n  value: 1\n', encoding='utf-8')

            first = self.conf_lib.getConf(str(conf_path), root_key='section')
            self.assertEqual(first, {'value': 1})
            self.assertIsNone(self.conf_lib.getConf(str(conf_path), root_key='missing_section'))

            # 修改文件但不传 force_reload，应仍命中缓存
            conf_path.write_text('section:\n  value: 2\n', encoding='utf-8')
            cached = self.conf_lib.getConf(str(conf_path), root_key='section')
            self.assertEqual(cached, {'value': 1})

            # force_reload=True 应重新从文件加载
            reloaded = self.conf_lib.getConf(str(conf_path), root_key='section', force_reload=True)
            self.assertEqual(reloaded, {'value': 2})


if __name__ == '__main__':
    unittest.main()
