# 界面设计

CellGame 的三个网页——世界观察台（服务端，默认 8080 端口）、物种实验室（玩家客户端，默认 8081 端口）和新手指南——共用一套"像素实验室"视觉语言，样式集中在 `shared/ui.css`，两个网页服务都以 `/ui.css` 提供。

## 风格

- **夜色底**：页面和面板是深墨蓝色，和 2.5D 视角的夜空一致，世界地图是画面的主角。
- **一个强调色**：生命绿（`--life`）只用于"活的"东西：在线状态、选中项、主按钮、实时数据和地图边框。
- **像素细节**：标志是一个 8×8 像素的细胞；状态灯、图例色块、开关都是方块；面板四角有像素角标，地图框的角标是生命绿；主按钮有一像素厚的底边，按下时下沉。
- **等宽数字**：时刻、细胞数、能量等数字和小标签用等宽字体，便于对齐和扫读。
- **少即是多**：面板默认只展示常用内容，进阶设置、日志和代码收在可展开的面板里。

## 组件

| 类名 | 用途 |
| --- | --- |
| `.topbar` `.brand` `.status` | 顶栏、标志和连接状态灯（`online` / `error`） |
| `.page` `.hero` `.layout` `.stack` | 页面骨架；`.layout` 的列由页面自己定义 |
| `.panel` `.panel-head` `.panel-title` | 面板；`.panel.feature` 让角标变成生命绿；`details.panel` 可折叠 |
| `.btn`（`primary` `ghost` `small` `icon`） | 按钮；`aria-pressed="true"` 显示为开启 |
| `.field` `.form-grid` `.switch` `.range-label` | 表单、开关和滑块标签 |
| `.map-frame` `.map-hud` `.hud-chip` `.map-empty` | 地图框、叠在地图上的读数和空状态 |
| `.toolbar` `.legend` `.legend-grid` | 地图工具栏和图例 |
| `.stats` `.stat` `.kv` `.kv-row` | 大数字统计和键值列表 |
| `.players` `.player` `.chat-log` `.chat-compose` | 玩家列表和公屏 |
| `.tag` `.kicker` `.hint` `.message` | 小标签、栏目名、提示和状态消息（`error`） |

颜色、字体等都是 `:root` 里的 CSS 变量（`--ink-0` 到 `--ink-4`、`--life`、`--mono` 等）。新增页面只需引用 `/ui.css`，再写少量页面布局样式。界面元素的 `id` 是页面脚本和测试使用的契约，改版时保持不变。
