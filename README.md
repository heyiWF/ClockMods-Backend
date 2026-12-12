# ClockMods 主题服务

面向 ClockMods Ultimate 与 Ultimate Compose 的只读目录与本机发布工具。Python 3.11+、SQLite，运行和测试仅用标准库。

## 快速开始

在仓库根目录执行以下命令。数据库默认位于当前目录，可用环境变量 THEME_DB 或全局参数 --db 指定其他路径。

```sh
python -m unittest -v
python service.py init
python service.py publish examples/theme.json
python service.py publish examples/second.json
python service.py serve
```

访问 http://127.0.0.1:8765/v1/catalog。开发服务器只监听回环。部署时将 service:application 交给 WSGI 服务器，在 HTTPS 反向代理后运行，确保服务进程和 CLI 的 THEME_DB 指向同一绝对路径。数据库和素材放在网站静态目录之外，限制写入权限。备份请使用 SQLite 的 backup 接口，保持版本历史和目录修订号连续。

Android 构建参数为 `-Pthemes.baseUrl=https://themes.example.org`，允许路径前缀，末尾不加斜杠。留空即可离线使用。客户端只通过 HTTPS 同步，不接受重定向。

## 发布与下架

- 按 examples 中的 JSON 创建新主题，首次版本从 1 开始。相同 ID 的 renderer 固定，修改标题、设计或素材都须递增 version。执行 `python service.py publish path/to/manifest.json`。撤销一次设计变更时，将旧内容以更高版本重新发布。
- `python service.py withdraw THEME_ID` 会从推荐列表移除该主题。已缓存版本可继续使用，文件仍是公开资源。`python service.py relist THEME_ID` 恢复推荐。重新发布会自动上架。
- 写入只通过受信任的本地 CLI 或导入任务完成。远程 API 仅支持 GET / HEAD。发布前请核实素材授权和显示效果。库中不保存客户端个人设置。
- 建议从脚本调用 service.initialize(path)、service.publish(path, manifest, files) 和 service.visibility(path, id, listed)。files 是槽位名到 bytes 的映射。单次事务写入 releases 历史、themes 当前指针、去重 assets 和 catalog 快照，任一步失败整体回滚。

## 接口

`GET /v1/catalog` 返回 UTF-8 JSON。目录和主题分别版本化。ETag 形如 `"clockmods-2"`，下次请求带 If-None-Match，未变化时返回 304。发布或上下架后 revision 递增。目录为完整快照，含下架项，最大 200 个 ID 和 1 MiB。为保证旧客户端可读，新模板或不兼容选项应使用新的协商版本，部署对应客户端后再启用。

```json
{"product":"clockmods","schemaVersion":1,"revision":0,"items":[]}
```

每项包含 listed 布尔值、manifest 主题描述和 assets 资源映射。每个槽位包含 size 字节数、sha256 小写摘要。通过 `GET /v1/assets/{sha256}` 获取不可变字节。素材不包含服务器路径或外部 URL。缺失资源返回 404。

## 主题格式

ID 必须为小写命名空间，最长 120 字符。title 与 author 最多 80 个 UTF-16 代码单元。version 是正 32 位整数。contract.py 是发布端的类型、范围和模板白名单。新增样式需同步扩展客户端解码、默认值、预览和实际渲染，并通过契约测试。

时钟 ID 前缀为 remote.clock.，支持 ultimate.dual_blocks、ultimate.orbit、ultimate.bubbles、ultimate.blend、ultimate.ribbon。options 可指定 background、panel、accent（#FFRRGGBB），布尔值 blur、cardShadow，以及 0–100 的 blurStrength、blurBrightness。

日历 ID 前缀为 remote.calendar.，支持 calendar.graphite、calendar.carbon、calendar.paper、calendar.poster、calendar.agenda。options 可指定 0–48 的 cornerRadiusDp 和 contract.py 中 CALENDAR_COLORS 列出的 #AARRGGBB 颜色。没有覆盖的属性继承原生模板。

两类主题都使用 schemaVersion 1，必须有 options 对象，assets 固定为空。同步成功后，已安装版本自动采用新设计。修改过的个人配色独立保存。
