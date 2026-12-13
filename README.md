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

## Docker 部署

同时运营两个应用时，推荐直接使用 [Mods-Theme-Console](https://github.com/heyiWF/Mods-Theme-Console) 的三服务部署。单独运行本仓库时，请安装 Docker Engine 和支持 --wait 的 Compose v2，在仓库根目录执行以下命令。

```sh
sh deploy.sh up
docker compose exec -T themes python service.py publish examples/theme.json
curl -fsS http://127.0.0.1:8765/v1/catalog
sh deploy.sh status
sh deploy.sh backup
```

脚本使用 Waitress、非 root 用户和只读容器文件系统，端口仅发布到本机。数据位于 Compose 命名卷 data 的 /data/themes.sqlite3。Windows 可直接执行 docker compose up -d --build --wait。可将自有主题目录只读挂载到 /input，使用 docker compose run --rm -v "$PWD/input:/input:ro" themes python service.py publish /input/theme.json。CLI 可直接发布，只向受信任运维开放容器权限。

升级前执行 sh deploy.sh backup，保留 backups 下生成的 SQLite 快照和当前 git rev-parse HEAD。然后 git pull --ff-only 并再次执行 sh deploy.sh up。回退程序时切回旧提交并重新构建。sh deploy.sh stop 保留数据库，避免使用 down -v。需要恢复数据库时，停止服务并将快照还原到新卷，验证 PRAGMA integrity_check 及 revision，再切换；已经同步到客户端的版本不可倒退。单个主题回退用更高版本重新发布。

排查可运行 sh deploy.sh logs。外部入口由反向代理终止 TLS，仅转发 /v1/。如果已有单独部署，接入统一面板时需在统一 Compose 中指定原卷名，避免两套服务占用同一端口。

## 开发者画板

通过统一面板投稿并上架的作品可用 GET 或 HEAD 请求 /v1/designs/{id}/{version}。先读取 /v1/catalog 中已上架的当前版本。未附带画板、已下架、旧版本都返回 404，客户端可回退到版本清单中的原生模板。支持 ETag 与 If-None-Match。升级后首次启动会创建空的 design_releases 表，不改旧版目录协议。

画板以 JSON 保存图层与设备参数，resources 以 SHA-256 为键，值给出 mime 与 size。通过 /v1/assets/{sha256} 读取并核对字节数与摘要。已发布的哈希文件可缓存，下架不撤销已分发的内容。草稿和审核素材不经此接口提供。详见 [画板说明](https://github.com/heyiWF/Mods-Theme-Console/blob/main/STUDIO.md)。

## 商店字体与按图层推荐

执行 `python service.py init` 或重新部署以幂等创建字体表，无需清库。运营可在统一面板的「字体商店」管理有分发许可的独立 TTF / OTF。命令行仅面向已在外部验证过字形和授权的文件。

```sh
python service.py publish-font ./face.ttf --title "示例" --author "作者" --license "OFL-1.1"
python service.py withdraw-font "$SHA256" 1
python service.py relist-font "$SHA256" 2
```

`GET /v1/fonts` 返回产品、schemaVersion 1 和 items，可使用 ETag。每项有 sha256、size、title、author、license、revision、listed。客户端只向同一来源的 `/v1/assets/{sha256}` 请求文件，验证大小和摘要。单文件最多 16 MiB。字体版本采用内容寻址，变更字形需发布新文件。上下架需带当前 revision。下架停止推荐，已发布作品固定使用的资源仍可访问。

Studio 作品沿用 `/v1/designs/{id}/{version}`，图层的 font 属性是该版本 resources 中的字体摘要或内置族名。每个主题最多 8 款字体、共 32 MiB。下载完整画板时自动导入引用的字体，按摘要复用，独立于字体商店是否仍有该条目。手动字体选择仅保存在客户端。现有 catalog 版本不会因单独上架字体而改变。

## 详情目录

`GET /v2/catalog` 保留 v1 的清单及上下架语义，schemaVersion 为 2。每项增加 details，包含 description（作者简介文案，最多 500 字）、updated（发布日，UTC+8）、bytes（清单、画板与去重后的素材总字节数）、fonts（独立字体数量）和 design（画板 SHA-256；原生模板为空串）。发布命令可追加 `--description "主题简介"`。旧版 /v1/catalog 结构及 ETag 不变。
