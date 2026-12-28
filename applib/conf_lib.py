import sys
import yaml
import os
if __name__ == '__main__':
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), os.path.pardir)))
#-#from applib.tools_lib import pcformat
from applib.log_lib import app_log
info, debug, error, warn = app_log.info, app_log.debug, app_log.error, app_log.warning

_cache_conf = {}

_PLACEHOLDER_AUTHKEYS = frozenset({
    'YOUR_MANAGER_AUTHKEY',
    'YOUR_AUDIO_MANAGER_AUTHKEY',
})
_AUTHKEY_SECTIONS = ('remote_manager', 'audio', 'itchat')


def _warn_if_placeholder_authkey(conf, conf_file_path):
    if not isinstance(conf, dict) or conf_file_path.lower().endswith('.example'):
        return
    weak_fields = []
    for section in _AUTHKEY_SECTIONS:
        section_conf = conf.get(section)
        if not isinstance(section_conf, dict) or 'custom_manager_authkey' not in section_conf:
            continue
        val = section_conf.get('custom_manager_authkey')
        if val is None or (isinstance(val, str) and (not val.strip() or val.strip() in _PLACEHOLDER_AUTHKEYS)):
            weak_fields.append(f'{section}.custom_manager_authkey')
    if weak_fields:
        warn(
            f'安全警告: {conf_file_path} 中的 {", ".join(weak_fields)} '
            f'仍使用模板公开占位值或空白！主程序会在局域网启动 Manager 监听，'
            f'请在运行前替换为高熵随机字符串并保持三处一致。'
        )


def getConf(conf_path='./pn_conf.yaml', root_key=None, force_reload=False):
    global _cache_conf
    conf_file_path = os.path.abspath(conf_path)
    conf = _cache_conf.get(conf_file_path, None)

    if conf is None or force_reload:
        if force_reload:
            debug(f'force load conf from file {conf_file_path}')
        if not os.path.exists(conf_file_path):
            if os.path.basename(conf_file_path) == 'pn_conf.yaml':
                raise FileNotFoundError(
                    f'配置文件不存在: {conf_file_path}。'
                    f'请先将 config/pn_conf.yaml.example 复制为 config/pn_conf.yaml，再按需修改配置。'
                )
            raise FileNotFoundError(f'配置文件不存在: {conf_file_path}。')
        with open(conf_file_path, 'r', encoding='utf-8') as f:
            conf = yaml.load(f, Loader=yaml.FullLoader)  # https://github.com/yaml/pyyaml/wiki/PyYAML-yaml.load(input)-Deprecation
        _warn_if_placeholder_authkey(conf, conf_file_path)
        _cache_conf[conf_file_path] = conf
#-#        debug('load done %s. %s key(s)', conf_file_path, len(conf))
#-#    else:
#-#        debug('get conf from cache %s', conf_file_path)

    if root_key:
        if root_key not in conf:
            error(f'conf no root_key {root_key} in {conf_file_path} !!!')
        conf = conf.get(root_key)

    return conf


if __name__ == '__main__':
    from applib.tools_lib import pcformat
# #    conf = getConf('./config/pn_conf.yaml')
    conf = getConf('./config/pn_filter.yaml')
    info(pcformat(conf))


