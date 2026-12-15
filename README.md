# ClockMods 主题服务

ClockMods Ultimate 与 Ultimate Compose 共用时钟、日历两类主题。服务以 Python、SQLite 和 Waitress 提供只读 HTTP 接口。发布工具在服务器本地写入，客户端无需管理凭据。

同时管理两个产品、开发者投稿和审核时，请按 [Mods Theme Console 部署说明](https://github.com/heyiWF/Mods-Theme-Console#一次部署三个服务) 一次启动三个服务。以下命令用于单独部署本仓库。

## Docker 部署

准备 Linux、Git、Docker Engine 和支持 `--wait` 的 Compose v2。首次构建需要访问镜像源和 PyPI。

```sh
git clone https://github.com/heyiWF/ClockMods-Backend.git
cd ClockMods-Backend
sh deploy.sh up
sh deploy.sh status
curl -fsS http://127.0.0.1:8765/v2/catalog
```

成功时返回产品标识 `clockmods` 和目录修订号 `revision`。服务只绑定宿主机回环地址，命名卷 `data` 保存 `/data/themes.sqlite3`。如需接入客户端，用 HTTPS 反向代理同时转发 `/v1/`、`/v2/`，保留 ETag。客户端默认离线。

## 试发与上下架

以下命令会直接改动目录，请在空的测试库执行。生产环境可通过面板审核后发布。

```sh
docker compose exec -T themes python service.py publish examples/theme.json --description "首次试发"
curl -fsS http://127.0.0.1:8765/v2/catalog
docker compose exec -T themes python service.py withdraw remote.clock.mint
docker compose exec -T themes python service.py relist remote.clock.mint
```

发布自有主题时，将清单放入仓库下的 `input/`，再以只读方式挂载。相同 ID 的 `renderer` 固定，更新需递增 `version`。下架保留已发布的资源和历史版本。

```sh
docker compose run --rm -v "$PWD/input:/publish:ro" themes python service.py publish /publish/theme.json
```

| GET / HEAD | 用途 |
| --- | --- |
| `/v2/catalog`、`/v1/catalog` | 详情目录与兼容目录，支持条件请求 |
| `/v1/designs/{id}/{version}` | 当前上架版本的 Studio 画板 |
| `/v1/fonts` | 商店字体目录 |
| `/v1/assets/{sha256}` | 按摘要读取素材 |

参阅 [接口、清单和字体发布](API.md) 与 [示例](examples/)。原生模板支持的颜色和参数见 [contract.py](contract.py)。

## 维护

```sh
sh deploy.sh logs
git rev-parse HEAD
sh deploy.sh backup
git pull --ff-only
sh deploy.sh up
sh deploy.sh status
```

将 `backups/` 里的 SQLite 快照和对应提交号异地保存。停机用 `sh deploy.sh stop`，保留数据卷。恢复时先在新卷校验数据库完整性、产品名和修订号，再切换。已分发的主题需要回滚时，用更高版本号重新发布旧设计。
