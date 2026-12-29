# 日本纯净家宽（住宅）订阅 · 每天自动更新

仓库：**https://github.com/zengzhenhao8-hub/jp-node-4e0579eb9c**

每天 **北京时间 02:00** 由 GitHub Actions 自动执行：大范围抓取公开免费源 → 全部经 4 个前置节点链式测延迟 → 用 IPPure 验 IP 纯净度 → 只保留「日本、住宅、非广播、fraudScore ≤ 15」的节点 → 取前 30 个写入订阅并重新推送。

> GitHub 的定时任务通常会有几分钟到十几分钟延迟，属正常现象。

## 订阅链接

| 客户端 | 链接 |
| --- | --- |
| Clash Verge / mihomo（最多 30 个日本纯净家宽节点） | `https://cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-clean.yaml` |
| Shadowrocket（base64 订阅，直接添加） | `https://cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-shadowrocket.txt` |
| Shadowrocket 明文 URI 列表 | `https://cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-shadowrocket-uris.txt` |
| Shadowrocket 用 Clash 格式配置（含代理链定义） | `https://cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-shadowrocket.yaml` |
| 本次更新结果（节点/IP/fraud/延迟） | `https://cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-clean-meta.json` |

Clash / mihomo 的 `jp-clean.yaml` 就是之前给你的同一条链接，**链接不变，内容每天变**。

## 节点是怎么找的

1. **候选来源**（全部公开免费、自动抓取）
   - VPN Gate 官方 CSV（`https://www.vpngate.net/api/iphone/`）
   - `xxl115/luban` 的 `vpngate-jp.yaml`、`config/jp-home-merge.yaml`
   - `maryking520/vpngate-jp-sub`、`xiaozeng2515/vpngate-jp-sub`
   - `Au1rxx/free-vpn-subscriptions`、`cheshi888/freesub-v2`、`lucas8864/freesub`、`such757/freeip` 的日本 country 列表
   - `marvin2019/residential-sub` 与 3 个长期保留的已知住宅节点（KDDI / SoftBank / NTTPC）
2. **链式测试**：所有候选都套在 4 个 `hysteria2` 前置（`FRONT-AUTO`，即 `dialer-proxy`）后面，用 mihomo 逐节点测延迟 —— 和最终配置的真实用法完全一致。
3. **纯度检测**：每个存活节点经自己的本地代理端口请求 `https://my.ippure.com/v1/info`，只保留：
   - `country == Japan`
   - `isResidential == true`（住宅）
   - `isBroadcast == false`（非广播，即原生）
   - `fraudScore <= 15`
4. **排序输出**：按 fraudScore 从低到高（同分按延迟）取前 30 个，写 `jp-clean.yaml` 与日期快照 `jp-clean-YYYY-MM-DD.yaml`；再挑其中非 OpenVPN 协议的节点生成 Shadowrocket 订阅，不足时用其他日本节点补位（命名为 `JP-SR-备-x`）。

## Shadowrocket（iPhone）用法

1. 首页右上角 **+** → **Subscribe（订阅）** → URL 粘贴上面的 `jp-shadowrocket.txt` 链接 → 保存。
2. 列表里有 `FRONT-hy2-1..4`（前置，仅到新加坡入口，不要直接拿它翻墙）和 `JP-SR-家宽-xx` / `JP-SR-备-xx`。
3. **必须做代理链**（这些日本节点直连是不通的）：
   - **方式 A（推荐，批量自动）**：长按订阅 → 重命名，记住名字（例如 `JPSR`）；点订阅旁的 ⓘ → 过滤/批量 → 脚本里加一行：
     ```
     if (!$server.title.startsWith('FRONT')) { $server.chain = "JPSR/FRONT-hy2-1"; }
     ```
     （把 `JPSR` 换成你的订阅名，`FRONT-hy2-1` 换成列表里实际存在的前置）
   - **方式 B（手动）**：节点 ⓘ → **代理通过** → 选 `FRONT-hy2-1`。每个 JP-SR 节点设一次。
   - **方式 C**：用 Shadowrocket 的「配置」导入 `jp-shadowrocket.yaml`（Clash 格式，内含 `dialer-proxy` 与分组，支持的版本可直接用；不支持就回到方式 A/B）。
4. 选一个 `JP-SR-家宽-xx` 节点连接即可。

> Shadowrocket 不支持 OpenVPN 协议，所以 30 个 Clash 纯净节点里如果是 openvpn 类型的不会出现在手机订阅里；手机订阅优先列非 OpenVPN 的住宅节点，其余用备用节点补齐。

## 链接「变了/不更新」怎么在 GitHub 上找

1. 打开仓库：**https://github.com/zengzhenhao8-hub/jp-node-4e0579eb9c**
2. 文件就是这些：
   - `jp-clean.yaml` —— Clash 最新版
   - `jp-clean-2026-12-30.yaml` 这类带日期的文件 —— 历史快照
   - `jp-shadowrocket.txt` / `jp-shadowrocket-uris.txt` / `jp-shadowrocket.yaml`
   - `jp-clean-meta.json` —— 本次选中的节点、IP、fraud、延迟
3. 点进文件，右上角 **Raw**，把地址里的 `raw.githubusercontent.com/zengzhenhao8-hub/jp-node-4e0579eb9c/main/` 换成
   `cdn.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/`，就是新的可用链接。
4. 如果刚更新完内容还是旧的：浏览器打开
   `https://purge.jsdelivr.net/gh/zengzhenhao8-hub/jp-node-4e0579eb9c@main/jp-clean.yaml`
   刷新 CDN 缓存，等 1 分钟再导入。
5. 看每天有没有跑成功：仓库 **Actions** 页 → `update-jp-clean`。

## 手动触发 / 修改

- 手动跑一次：GitHub 仓库 → **Actions** → `update-jp-clean` → **Run workflow**。
- 改时间/节点数/纯度阈值：改 `scripts/update.py`（`--min-clean`、`fraud <= 15` 等）或 `.github/workflows/update-jp-clean.yml` 的 cron 后提交即可。
- 本地测试：
  ```
  pip install pyyaml
  python scripts/update.py --mihomo /path/to/mihomo --outdir .
  ```

## 注意

- 节点都来自公开免费源，寿命不可控；每天会自动换一批。前置节点（`cried-*.tun.ply.gg`）如果失效，需要改 `scripts/update.py` 里的 `FRONT_NODES`。
- 本仓库是公开仓库，订阅里包含节点凭据，请勿外传。
- 仅供个人学习网络技术使用。
