# prom_notify
promotion notify for smzdm and manmanbuy


安装依赖:

    pip install -r requirements.txt

    遇到找不到 portaudio.h:

        sudo -H apt install portaudio19-dev

## 配置说明

仓库不内置本地私有配置文件 `config/pn_conf.yaml`（已加入 `.gitignore`），请先从模板复制后再按需填写：

- Linux / macOS：

      cp config/pn_conf.yaml.example config/pn_conf.yaml

- Windows PowerShell：

      Copy-Item config\pn_conf.yaml.example config\pn_conf.yaml

> **重要安全提示（首次运行前必做）**：
> 1. **必须替换 Manager `authkey`**：主程序 `pn.py` 启动时会无条件在局域网 IP 上启动跨进程 Manager 监听（`applib/manager.py`）。首次运行前务必将 `config/pn_conf.yaml` 中 `remote_manager.custom_manager_authkey`、`audio.custom_manager_authkey`、`itchat.custom_manager_authkey` 三处公开占位值全部替换为**同一个高熵随机字符串**（例如执行 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成）。若未替换，配置加载时会输出安全警告。
> 2. **隔离 Cookie 并提前创建目录**：模板默认将 `coupon.cookie_dir` 与 `discuz` 论坛的 `cookie_file` 指向已加入 `.gitignore` 的 `./var/cookies` 目录（也可改为仓库外的私有绝对路径）。源码不会自动创建目录，启用优惠券或论坛模块前请先手动创建（Linux/macOS 可执行 `mkdir -p var/cookies && chmod 700 var/cookies`，Windows PowerShell 可执行 `New-Item -ItemType Directory -Force var\cookies`），且严禁将真实账号、密码、Cookie、API Key、Secret 或 AuthKey 提交到版本控制。

主要配置段说明：

| 配置段 | 对应模块 | 用途 |
| :--- | :--- | :--- |
| `proc_title` / `only_check_connection` / `prom_notify` | `pn.py` | 进程名、连通性测试模式、进度文件、轮询间隔、静音与功能开关 |
| `redis` / `cache` | `pn.py`、`applib/cache_lib.py` | 同步去重 Redis 与异步 Redis 连接池（含 `default`、`sis`、`cl`） |
| `net` | `applib/net_lib.py`、`applib/sis_server.py` | HTTP 请求 `User-Agent` |
| `filter` | `applib/filter_lib.py`、`pn.py` | 过滤规则（`config/pn_filter.yaml`）与结巴自定义词典（`config/jieba_userdict.txt`） |
| `orm` / `db` | `applib/orm_lib.py`、`applib/db_lib.py` | 历史记录数据库（主程序默认使用 `orm`，模板默认 `orm.conn_str`、`orm.sis.conn_str`、`orm.cl.conn_str` 指向同一 SQLite 文件） |
| `remote_manager` | `applib/manager.py` | 跨进程 Manager 端口与局域网认证键（首次运行前必改） |
| `audio` / `t2s` | `applib/audio_lib.py`、`applib/t2s_lib.py` | 语音播报与百度/讯飞语音合成参数 |
| `coupon` | `applib/coupon_lib.py` | 京东优惠券自动领取（`geckodriver`、Cookie 目录与账号占位符） |
| `itchat` | `applib/wx_lib.py`、`applib/sendmsg2wx_lib.py` | 个人微信推送配置 |
| `wework` | `applib/wework_lib.py` | 企业微信应用推送配置 |
| `discuz` | `applib/discuz_lib.py`、`applib/sis_server.py` | 论坛抓取配置（模板默认全部禁用；注意 `ignore_keyword` 不可留空列表 `[]`） |
| `sis_server` / `transmission` | `applib/sis_server.py` | 可选 Web 服务与 Transmission RPC 配置 |

常用可选功能开关（位于 `prom_notify` 段，模板默认关闭或静音）：

- `enable_coupon`: 是否启用京东优惠券检查与自动领取（默认 `false`）
- `enable_wx`: 是否启用个人微信 `itchat` 推送（默认 `false`）
- `enable_wework`: 是否启用企业微信 API 推送（默认 `false`）
- `slience`: 是否静音（默认 `true`；注意保留源码既有拼写 `slience`，勿改为 `silence`）
- `only_check_connection`（顶层）: 设为 `true` 时仅执行网络连通性检查

## 首次运行初始化数据库

`applib/orm_lib.py` 在运行时不会自动建表（文件底部保留了 `createTable` 函数，但默认未在主流程调用）。首次运行前请先依据 `config/pn_conf.yaml` 的 `orm` 配置初始化数据表：

- 仅运行主程序 `pn.py`（初始化 `item` 表）：

      python -c "from sqlalchemy import create_engine; from applib.conf_lib import getConf; from applib.orm_lib import Item; cfg = getConf('config/pn_conf.yaml', root_key='orm'); Item.__table__.create(bind=create_engine(cfg['conn_str']), checkfirst=True)"

- 同时启用论坛抓取（`applib/discuz_lib.py`）与 Web 服务（`applib/sis_server.py`）时，还需初始化 `sist`、`clt` 表（模板默认 `orm.conn_str`、`orm.sis.conn_str`、`orm.cl.conn_str` 指向同一数据库，可直接一次性创建 `item`、`sist`、`clt` 三张表；若将 `orm.sis` 或 `orm.cl` 拆分为独立库，请注意 `SisClDB` 仅从 `orm.conn_str` 读取，并按需分别对目标库建表）：

      python -c "from sqlalchemy import create_engine; from applib.conf_lib import getConf; from applib.orm_lib import Base; cfg = getConf('config/pn_conf.yaml', root_key='orm'); Base.metadata.create_all(bind=create_engine(cfg['conn_str']))"

## 运行步骤

1. 按上方说明安装 Python 与系统依赖。
2. 将 `config/pn_conf.yaml.example` 复制为 `config/pn_conf.yaml`，**立即将 `remote_manager`、`audio`、`itchat` 三处的 `custom_manager_authkey` 替换为同一高熵随机字符串**，并配置本地 Redis、数据库路径以及要启用的模块参数。
3. 若启用 `coupon` 或 `discuz` 模块，请先手动创建 Cookie 目录（模板默认 `./var/cookies`）。
4. 按上方「首次运行初始化数据库」步骤完成建表（主程序至少需要 `item` 表；启用论坛模块还需 `sist`、`clt` 表）。
5. 按需编辑过滤规则 `config/pn_filter.yaml` 与分词词典 `config/jieba_userdict.txt`。
6. 启动 Redis 服务后运行主程序：

       python pn.py

   首次调试可先将 `only_check_connection` 设为 `true` 验证网络连通性。

可选独立模块（需先完成对应配置段与建表）：

    python applib/sis_server.py
    python applib/sendmsg2wx_lib.py

