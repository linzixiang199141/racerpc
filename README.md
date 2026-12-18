# RaceRPC（飞驿）

RaceRPC 是支持 Java、Go、Node.js 和 Python 的 RPC 框架。四端通过 RACE 原生协议互通。本地调试先启动 `ProviderApplication`（RACE，默认端口 `18888`），再启动 `ConsumerApplication`，访问 `http://127.0.0.1:18889/hello?name=Lin` 即可完成一次调用。

| SDK | 接入入口 |
| --- | --- |
| Java | Maven 坐标 `com.jd.middleware:racerpc-java`，Spring Boot 项目可引入 `com.jd.middleware:racerpc-spring-boot-starter` |
| Go | Go 模块 `github.com/jd-middleware/racerpc-go`，客户端包为 `github.com/jd-middleware/racerpc-go/client` |
| Node.js | 在本地安装 `npm install ./racerpc-node`，通过 `require('racerpc-node')` 使用 `Client` 和 `Server` |
| Python | 在虚拟环境中运行 `python -m pip install ./racerpc-python`，通过 `from racerpc.client import Client` 使用客户端 |

[网页版接入指南](docs/site/index.html) · [技术手册](docs/IntegrationGuide.md) · [协议与架构](docs/TRD.md) · [跨语言验证脚本](ci/conformance.sh)

[方法监控与慢接口排查](monitoring/README.md)

在本地浏览网页版，可直接打开 `docs/site/index.html`，或在仓库根目录运行 `python3 -m http.server 8000 --bind 127.0.0.1` 后访问 `http://127.0.0.1:8000/docs/site/`。
