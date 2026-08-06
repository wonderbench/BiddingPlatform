# 标书 AI · 可复用设计风格规范（Design Tokens）

> 文档版本：V1.1  
> 编制日期：2026-08-06  
> 来源：参考 CSS 设计稿（1920×1080 工作台）提炼，去除绝对定位与业务文案，仅保留可复用风格  
> 用途：颜色、文案密度、组件规格的详细草稿  
> 配套：`标书AI产品前端界面深化设计.md`  
> **权威基线**：仓库根目录 `DESIGN.md` + `web/src/styles/tokens.css`。若本文与之冲突（尤其是 Header/Sider 尺寸），**以 DESIGN.md / tokens.css 为准**（实现为 Header 56 / Sider 220；本文稿面 72 / 284 仅作历史参考）。  
> **强制约束**：见 §1.1 文案与信息密度——页面以干净整洁为先，禁止堆砌 subtitle / 二次说明废话

---

## 1. 风格一句话

**浅灰底 + 白卡片 + 品牌蓝点缀**的 B 端工作台风格：信息层级靠字色与字号，交互靠蓝色，状态靠红/绿/橙，阴影轻、圆角克制。**一屏只做必要信息，不靠废话说明自己。**

### 1.1 文案与信息密度约束（开发 / AI 生成 UI 必须遵守）

> 目标：界面干净、可扫读、少字。控件本身说清楚，不靠旁白解释。

#### 禁止（默认不要写）

| 类型 | 反例（禁止） | 说明 |
|---|---|---|
| 页面/区块副标题 | 「智能解析招标文件，轻松完成投标响应」 | 营销句、空话 |
| 卡片二次说明 | 「上传后系统将自动分析评分点与废标条款」 | 流程常识，用户点进去才需要知道 |
| 字段 helper 废话 | 「请填写项目名称以便后续识别」 | label 已够 |
| 重复标题 | 页标题「新建标书」+ 卡片标题「新建标书」+ 再来一句说明 | 只留一处 |
| 英文装饰副标 | Logo 下常驻 `Data Middle Platform` 类英文（非必要） | 标书产品默认不放 |
| 欢迎横幅长文 | 「系统管理员您好，祝您开心每一天」+ 登录时间堆砌 | 首页用短问候或直接进业务 |
| 空状态作文 | 「暂无数据，快去创建你的第一份标书开启高效之旅吧～」 | 一句「暂无标书」+ 主按钮即可 |
| 步骤旁旁白 | 每一步下挂长说明列表 | 步骤名自解释；详情放该步表单内 |
| Tooltip 复读 | 按钮「导出」再 tooltip「点击导出文档」 | 禁止同义反复 |
| AI 口吻填充 | 「为了更好地…」「您可以…」「建议您…」成段 | UI 不是客服话术 |

#### 允许（仅必要时）

| 类型 | 条件 | 正例 |
|---|---|---|
| 一行错误/门禁 | 阻断操作或有法律/废标风险时 | 「评分标准为空，确认按自建目录写作？」 |
| 字段约束提示 | 格式/大小/必填规则，且放在控件近旁 | 「支持 PDF/DOCX，≤200MB」 |
| 状态原因 | 失败/部分成功必须说明下一步 | 「解析超时。可上传 MD 或手动补录」 |
| 一次性引导 | 用户主动点「帮助/教程」才出现 | 不默认铺在业务页 |
| AI 生成声明 | 固定短句、一处即可 | 「内容由 AI 生成，请人工审核」 |

#### 密度硬规则

1. **一区块一标题**：Section 只有标题（+ 可选「更多」），**禁止标题下再跟 subtitle**。  
2. **表单默认无 Form.Item `extra` / `help`**：除非校验失败或格式约束。  
3. **卡片内禁止「标题 + 描述 + 按钮」三段式营销卡**：快捷入口只要「图标 + 名称」；需要说明时用 Tooltip（≤20 字）且非同义反复。  
4. **首页/列表优先「数据与操作」**：少 Banner、少功能亮点、少版本动态长文。  
5. **Alert 默认 closable，且全文 ≤ 40 字**；能改成 inline 错误就不做顶部横幅。  
6. **占位符（placeholder）≠ 说明文案**：placeholder 写示例值（如「道路综合养护」），不写「请输入…以便…」。  
7. **AI / 代码生成页面时的自检清单**（合并前必过）：
   - [ ] 本页是否存在任何「解释产品在干什么」的句子？有则删。  
   - [ ] 同一信息是否出现超过一次？有则合并。  
   - [ ] 去掉所有 subtitle 后，用户是否仍能完成主任务？能则保持去掉。  
   - [ ] 空状态是否超过「短句 + 一个主按钮」？超则砍。

#### 文案句式偏好

| 场景 | 用 | 不用 |
|---|---|---|
| 按钮 | 开始解析 / 保存 / 下一步 | 立即开启智能解析之旅 |
| 空列表 | 暂无标书 | 这里空空如也，创建后将展示… |
| 失败 | 解析失败，请重试或上传 MD | 很抱歉，系统暂时无法…您可以尝试… |
| 确认 | 评分标准为空，仍继续？ | 检测到评分标准可能尚未完善，为了… |

#### 与 Token 的关系

- `--color-text-secondary` / `tertiary` **不是**给「随便加说明文字」用的；优先用于列表次要字段、占位、未选中态。  
- 没有内容时，**不要为了用上 secondary 色而造一句说明**。  
- Logo 英文副标 `--color-text-subtitle-en`：**默认不启用**；仅品牌强制要求时再开。

---

## 2. 设计 Token（推荐直接落 CSS Variables）

将下列内容保存为 `tokens.css`（或注入 Ant Design `ConfigProvider.theme`）。

```css
:root {
  /* ========== Color · Brand ========== */
  --color-brand-primary: #3E7BFA;   /* 主按钮、激活、强调数字、图标 */
  --color-brand-link: #0063F7;      /* 「更多」链接、次级强调文字 */
  --color-brand-deep: #1D51BC;      /* 插画/图标深色蓝 */
  --color-brand-mid: #0079D8;       /* 角标底、辅助蓝 */
  --color-brand-soft: #9FBEFF;      /* 浅蓝装饰 */

  /* ========== Color · Neutrals ========== */
  --color-bg-page: #F6F7FB;         /* 整页底 */
  --color-bg-muted: #F5F5F5;        /* 次级底、面包屑条、内容浅底 */
  --color-bg-surface: #FFFFFF;      /* 顶栏、侧栏、卡片 */
  --color-bg-overlay-soft: rgba(255, 255, 255, 0.26);

  --color-text-primary: #1C1C28;    /* 标题、正文主色 */
  --color-text-secondary: #555770;  /* 列表次要文案、公告行；禁止当页面 subtitle 滥用 */
  --color-text-tertiary: #606677;   /* 面包屑未选、搜索占位、次要菜单 */
  --color-text-quaternary: #A9A9AF; /* 日期、FAQ、弱提示 */
  --color-text-inverse: #FFFFFF;
  --color-text-inverse-muted: rgba(255, 255, 255, 0.5);
  --color-text-subtitle-en: #465B65; /* 英文副标题 */

  --color-border: #DADCE1;          /* 分割线、下拉项底边 */
  --color-border-soft: #DDE6E9;     /* 区块分隔线（可 opacity 弱化） */
  --color-divider-ghost: rgba(96, 97, 112, 0.16); /* 卡片描边感 */
  --color-icon-muted: #999999;
  --color-icon-dark: #1C1C28;

  /* ========== Color · Status ========== */
  --color-danger: #FF3B3B;          /* 待办数、错误 */
  --color-danger-alt: #FF3535;
  --color-danger-badge: #FF3F68;    /* 消息红点 */
  --color-success: #06C270;         /* 已处理 */
  --color-warning: #FF8800;         /* 质量问题等 */
  --color-warning-soft: #FFCC00;

  /* ========== Gradient（点缀，勿大面积铺） ========== */
  --gradient-brand-teal-blue: linear-gradient(135deg, #60F7C0 0%, #098BCE 100%);
  --gradient-brand-blue-soft: linear-gradient(
    180deg,
    #ffffff 0%,
    #fcfeff 50%,
    #f4f8ff 80%,
    #e9f1ff 100%
  );
  --gradient-brand-blue-bar: linear-gradient(
    90deg,
    #b7d1ff 0%,
    #dfe8ff 20%,
    #ffffff 52%,
    #edf2ff 85%,
    #d3dfff 100%
  );
  --gradient-avatar-blue: linear-gradient(31.2deg, #3068d5 29.51%, #35adfd 94.46%);
  --gradient-avatar-cyan: linear-gradient(39.96deg, #00c0db 14.57%, #368ce2 76.24%);
  --gradient-avatar-green: linear-gradient(304.03deg, #5fc977 10.42%, #388e4b 60.74%);
  --gradient-avatar-mint: linear-gradient(108.62deg, #5cefc6 4.11%, #03bcdb 87.4%);
  --gradient-banner-fade: linear-gradient(
    180deg,
    rgba(255, 255, 255, 0.549) 0%,
    #ffffff 100%
  );

  /* ========== Typography ========== */
  --font-sans: "Microsoft YaHei UI", "PingFang SC", "Helvetica Neue", Arial, sans-serif;
  --font-en: Verdana, "Helvetica Neue", Arial, sans-serif;

  --font-size-xs: 12px;    /* 英文副标、小按钮字 */
  --font-size-sm: 13px;    /* 角标数字 */
  --font-size-md: 14px;    /* 列表正文、公告行、二级菜单 */
  --font-size-base: 16px;  /* 导航、待办标签、面包屑、「更多」 */
  --font-size-lg: 20px;    /* 区块标题、欢迎语、团队名 */
  --font-size-xl: 24px;    /* 产品名 Logo 旁 */
  --font-size-2xl: 28px;   /* 工作空间名、指标数 */
  --font-size-3xl: 30px;   /* 统计大数字 */

  --line-height-xs: 15px;
  --line-height-sm: 17px;
  --line-height-md: 18px;
  --line-height-base: 20px;
  --line-height-lg: 25px;
  --line-height-xl: 30px;
  --line-height-2xl: 36px;
  --line-height-3xl: 38px;

  --font-weight-regular: 400;
  /* 稿面几乎全是 Regular；标题加粗建议业务侧用 500/600，勿超过 600 */

  /* ========== Shadow ========== */
  --shadow-page: 0 60px 90px rgba(0, 0, 0, 0.2);           /* 整页氛围，少用 */
  --shadow-card: 0 20px 32px rgba(96, 97, 112, 0.102);      /* 主卡片 */
  --shadow-dropdown: 0 16px 24px rgba(96, 97, 112, 0.161);  /* 下拉/浮层 */
  --shadow-btn: 0 4px 8px rgba(96, 97, 112, 0.161);         /* 小按钮/FAB */

  /* ========== Radius（稿面偏直角，建议统一给轻度圆角便于现代 UI） ========== */
  --radius-none: 0;
  --radius-sm: 4px;    /* 输入框、小标签 */
  --radius-md: 8px;    /* 卡片（推荐开发采用，稿面多为直角） */
  --radius-lg: 12px;   /* 大面板 */
  --radius-pill: 999px;

  /* ========== Spacing（8px 网格，由比例推算常用档） ========== */
  --space-4: 4px;
  --space-8: 8px;
  --space-12: 12px;
  --space-16: 16px;
  --space-20: 20px;
  --space-24: 24px;
  --space-32: 32px;
  --space-40: 40px;
  --space-48: 48px;

  /* ========== Layout（1920 参考，开发按 flex 实现） ========== */
  --layout-canvas-w: 1920px;
  --layout-canvas-h: 1080px;
  --layout-header-h: 72px;     /* ≈ 6.67% × 1080 */
  --layout-sider-w: 284px;     /* ≈ 14.79% × 1920 */
  --layout-content-gutter: 24px;
  --layout-card-gap: 16px;
  --layout-section-gap: 24px;

  /* ========== Motion ========== */
  --ease-standard: cubic-bezier(0.4, 0, 0.2, 1);
  --duration-fast: 150ms;
  --duration-normal: 240ms;
}
```

---

## 3. 颜色使用规则（防乱用）

| Token | 用在哪 | 不要用在哪 |
|---|---|---|
| `#3E7BFA` | 主按钮、选中导航、关键数字、步骤激活 | 大面积背景铺色 |
| `#0063F7` | 文本链接「更多」、侧栏选中文字 | 与 primary 混用同一按钮 |
| `#1C1C28` | 几乎所有标题与正文 | 禁用态 |
| `#555770` | 说明句、列表主文 | 标题 |
| `#606677` | 未激活面包屑、占位符 | 正文主阅读 |
| `#A9A9AF` | 时间戳、弱辅助 | 可点击文字 |
| `#F6F7FB` | 页面底 | 卡片内部 |
| `#FFFFFF` | 顶栏/侧栏/卡片 | 与 page 底对比不够时不要叠两层白 |
| `#FF3B3B` | 紧急待办数、错误 | 普通强调 |
| `#06C270` | 成功/已完成数 | 链接 |
| `#FF8800` | 预警类指标 | 主按钮 |

**语义映射（对接前端深化设计）：**

```text
解析成功 / 章节完成 → --color-success
解析失败 / 废标高风险 → --color-danger
部分成功 / 低置信 / 待核对 → --color-warning
进行中 / 链接 / 主操作 → --color-brand-primary | link
```

---

## 4. 字体层级（可直接当 Type Scale）

| 层级名 | Size / LH | Color | 场景 |
|---|---|---|---|
| Display 数字 | 30 / 38 | brand 或 status | 待办统计大数 |
| Title 工作区名 | 28 / 36 | primary | 空间名、大指标 |
| Logo 中文 | 24 / 30 | primary | 顶栏产品名 |
| Section Title | 20 / 25 | primary | 「工作空间」「待办事项」「公告」 |
| Section Title 强调 | 20 / 25 | brand-primary | 「快速开始」类引导标题 |
| Body | 16 / 20 | primary | 导航、待办标签、欢迎副信息 |
| Body 次要 | 16 / 20 | secondary / tertiary | 说明、面包屑未选 |
| Link | 16 / 20 | brand-link | 「更多」 |
| Caption | 14 / 18 | primary / secondary | 卡片标签、公告行、二级菜单 |
| Meta | 14 / 18 | quaternary | 日期 |
| Tiny / EN | 12 / 15 | subtitle-en | 英文副标题 |
| Badge | 13 / 17 | brand-primary | 角标数字 |
| Chip 小按钮 | 12 / 15 | inverse `#FAFAFA` | 实心小按钮上的字 |

字重默认 **400**；需要层级时：Section Title 可用 `500`，统计数字保持 `400` 即可（与稿一致）。

---

## 5. 阴影与层级

| 层级 | Shadow | 组件 |
|---|---|---|
| L0 页面 | 无或 `--shadow-page`（登录氛围） | 画布 |
| L1 卡片 | `--shadow-card` | 工作空间卡、内容面板 |
| L2 浮层 | `--shadow-dropdown` | 下拉菜单、更多面板 |
| L3 控件 | `--shadow-btn` | 主色小按钮、添加按钮 |

卡片描边可用：`box-shadow: var(--shadow-card);` 或 `border: 1px solid var(--color-divider-ghost);`（稿中大量 `rgba(96,97,112,0.16)` 叠在白底上模拟描边）。

---

## 6. 布局骨架（复用结构，不用绝对定位）

```text
┌──────────── Header 72px · bg surface · 底部分割可选 ────────────┐
│ Logo(24) + 英文副标(12)     搜索     通知红点   头像菜单          │
├──────── Sider 284px ─┬──────── Content bg page ────────────────┤
│ 一级菜单 16/#1C1C28   │ 可选：顶 Banner brand-link 欢迎条        │
│ 选中：字 brand-link   │ 面包屑条 bg-muted · 选中项 brand         │
│ 子菜单 14             │ 卡片网格 gap 16–24 · 白卡片 + card阴影   │
│ 角标 pill brand       │ Section: 左标题20 + 右「更多」link16     │
│ 底：帮助块 brand 底   │                                         │
└───────────────────────┴─────────────────────────────────────────┘
```

**关键比例（仅作参考，实现用固定像素/ flex）：**

| 区域 | 稿面比例 | 建议实现 |
|---|---|---|
| 侧栏宽 | ≈14.8% | `284px`，可收起 `64px` |
| 顶栏高 | ≈6.7% | `72px` |
| 内容左右边距 | ≈1.25%–2% | `24px` |
| 主列 / 右列 | ≈ 中 50% + 右 30% | `1fr 360px` 或 `2fr 1fr` |

---

## 7. 可复用组件样式规格

### 7.1 顶栏 Header

```css
.app-header {
  height: var(--layout-header-h);
  background: var(--color-bg-surface);
  display: flex;
  align-items: center;
  padding: 0 var(--space-24);
  border-bottom: 1px solid var(--color-border-soft);
}
.app-logo-title {
  font-size: var(--font-size-xl);
  line-height: var(--line-height-xl);
  color: var(--color-text-primary);
}
.app-logo-sub {
  font-family: var(--font-en);
  font-size: var(--font-size-xs);
  line-height: var(--line-height-xs);
  color: var(--color-text-subtitle-en);
}
```

### 7.2 搜索框

```css
.app-search {
  height: 36px;
  min-width: 220px;
  background: var(--color-bg-surface);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  color: var(--color-text-tertiary);
  /* 稿中有 #999 蒙层感，实现用浅灰边即可 */
  box-shadow: inset 0 0 0 1px #e5e6eb;
}
.app-search::placeholder { color: var(--color-text-tertiary); }
```

### 7.3 侧栏导航

```css
.app-sider {
  width: var(--layout-sider-w);
  background: var(--color-bg-surface);
  padding: var(--space-16) var(--space-12);
}
.nav-item {
  height: 40px;
  padding: 0 var(--space-12);
  font-size: var(--font-size-base);
  color: var(--color-text-primary);
  border-radius: var(--radius-sm);
}
.nav-item.is-active {
  color: var(--color-brand-link);
  background: rgba(62, 123, 250, 0.06); /* 稿未给底，建议补轻底提升可点性 */
}
.nav-sub-item {
  font-size: var(--font-size-md);
  color: var(--color-text-primary);
  padding-left: var(--space-32);
}
.nav-sub-item.is-active { color: var(--color-brand-link); }
.nav-badge {
  min-width: 18px;
  height: 18px;
  border-radius: var(--radius-pill);
  background: var(--color-brand-mid);
  color: var(--color-brand-primary);
  font-size: var(--font-size-sm);
  /* 稿为蓝底蓝字偏浅；实装可用白字+ brand-primary 底更清晰 */
}
```

### 7.4 面包屑 / 页签条

```css
.page-tabs {
  height: 40px;
  background: var(--color-bg-muted);
  padding: 0 var(--space-24);
  display: flex;
  gap: var(--space-24);
  align-items: center;
}
.page-tab {
  font-size: var(--font-size-base);
  color: var(--color-text-tertiary);
}
.page-tab.is-active {
  color: var(--color-brand-primary);
  font-weight: 500;
}
```

### 7.5 区块标题行（Section Header）

```css
/* 禁止在 section-title 下再挂 .section-subtitle / 描述段落（§1.1） */
.section-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: var(--space-16);
}
.section-title {
  font-size: var(--font-size-lg);
  line-height: var(--line-height-lg);
  color: var(--color-text-primary);
}
.section-more {
  font-size: var(--font-size-base);
  color: var(--color-brand-link);
  cursor: pointer;
}
.section-more.is-muted {
  color: var(--color-text-tertiary); /* 稿中个别「更多」用 #606677 */
}
```

### 7.6 白卡片

```css
.card {
  background: var(--color-bg-surface);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: var(--space-24);
}
.card-flat {
  background: var(--color-bg-surface);
  box-shadow: none;
  border: 1px solid var(--color-divider-ghost);
}
```

### 7.7 统计卡（待办类）

```css
.stat-card {
  background: var(--color-bg-surface);
  border: 1px solid var(--color-divider-ghost);
  border-radius: var(--radius-md);
  padding: var(--space-16) var(--space-20);
}
.stat-label {
  font-size: var(--font-size-base);
  color: var(--color-text-primary);
}
.stat-value {
  font-size: var(--font-size-3xl);
  line-height: var(--line-height-3xl);
}
.stat-value.is-danger { color: var(--color-danger); }
.stat-value.is-primary { color: var(--color-brand-primary); }
.stat-value.is-success { color: var(--color-success); }
.stat-value.is-warning { color: var(--color-warning); }
```

左侧可配小插画区，背景用 `--gradient-brand-blue-soft`，图标主色 `--color-brand-primary`。

### 7.8 按钮

```css
.btn-primary {
  background: var(--color-brand-primary);
  color: var(--color-text-inverse);
  border: none;
  border-radius: var(--radius-sm);
  height: 36px;
  padding: 0 16px;
  font-size: var(--font-size-base);
  box-shadow: var(--shadow-btn);
}
.btn-primary:hover { filter: brightness(1.05); }
.btn-primary:active { filter: brightness(0.95); }

.btn-chip {
  /* 稿中「更多」实心小条 */
  background: var(--color-brand-primary);
  color: #fafafa;
  font-size: var(--font-size-xs);
  line-height: var(--line-height-xs);
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-btn);
}

.btn-link {
  background: transparent;
  border: none;
  color: var(--color-brand-link);
  font-size: var(--font-size-base);
}
```

### 7.9 列表行（公告）

```css
.list-row {
  display: flex;
  justify-content: space-between;
  gap: var(--space-16);
  padding: var(--space-12) 0;
  font-size: var(--font-size-md);
  line-height: var(--line-height-md);
}
.list-row-title { color: var(--color-text-secondary); }
.list-row-meta { color: var(--color-text-quaternary); flex-shrink: 0; }
.list-row + .list-row { border-top: 1px solid var(--color-border); }
```

### 7.10 欢迎 Banner

```css
.welcome-banner {
  background: var(--color-brand-link); /* #0063F7 */
  color: var(--color-text-inverse);
  border-radius: var(--radius-md);
  padding: var(--space-20) var(--space-24);
  position: relative;
  overflow: hidden;
}
.welcome-banner-title { font-size: var(--font-size-lg); }
.welcome-banner-meta {
  font-size: var(--font-size-base);
  color: var(--color-text-inverse-muted);
}
/* 右侧可用半透明白渐变装饰，勿挡文字 */
```

### 7.11 侧栏底部「帮助」块

```css
.sider-help {
  background: var(--color-brand-primary);
  border-radius: var(--radius-md);
  padding: var(--space-16);
  color: var(--color-text-inverse);
}
.sider-help-title { font-size: var(--font-size-base); }
.sider-help-links {
  margin-top: var(--space-8);
  font-size: var(--font-size-md);
  color: var(--color-text-quaternary); /* 稿用 #A9A9AF 在蓝底上偏弱，可改为 rgba(255,255,255,.75) */
}
```

### 7.12 下拉菜单

```css
.dropdown-panel {
  background: var(--color-bg-surface);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-dropdown);
  min-width: 160px;
  padding: var(--space-8) 0;
}
.dropdown-item {
  padding: var(--space-12) var(--space-16);
  font-size: var(--font-size-base);
  color: var(--color-text-primary);
  border-bottom: 1px solid var(--color-border);
}
.dropdown-item:last-child { border-bottom: none; }
.dropdown-item:hover { background: var(--color-bg-muted); }
```

### 7.13 团队/空间入口卡

```css
.team-card {
  display: flex;
  align-items: center;
  gap: var(--space-12);
  padding: var(--space-16);
  background: var(--color-bg-surface);
  border: 1px solid var(--color-divider-ghost);
  border-radius: var(--radius-md);
}
.team-avatar {
  width: 40px;
  height: 40px;
  border-radius: var(--radius-sm);
  background: var(--gradient-brand-teal-blue); /* 或 avatar-* 渐变轮换 */
}
.team-name {
  font-size: var(--font-size-lg);
  color: var(--color-text-primary);
}
```

---

## 8. Ant Design 主题映射（可直接粘贴）

```ts
import type { ThemeConfig } from "antd";

export const bidTheme: ThemeConfig = {
  token: {
    colorPrimary: "#3E7BFA",
    colorLink: "#0063F7",
    colorSuccess: "#06C270",
    colorWarning: "#FF8800",
    colorError: "#FF3B3B",
    colorText: "#1C1C28",
    colorTextSecondary: "#555770",
    colorTextTertiary: "#606677",
    colorTextQuaternary: "#A9A9AF",
    colorBorder: "#DADCE1",
    colorBorderSecondary: "#DDE6E9",
    colorBgLayout: "#F6F7FB",
    colorBgContainer: "#FFFFFF",
    colorBgElevated: "#FFFFFF",
    borderRadius: 8,
    fontFamily:
      '"Microsoft YaHei UI", "PingFang SC", "Helvetica Neue", Arial, sans-serif',
    fontSize: 14,
    boxShadow:
      "0 20px 32px rgba(96, 97, 112, 0.102)",
    boxShadowSecondary:
      "0 16px 24px rgba(96, 97, 112, 0.161)",
  },
  components: {
    Layout: {
      headerBg: "#FFFFFF",
      siderBg: "#FFFFFF",
      bodyBg: "#F6F7FB",
      headerHeight: 72,
    },
    Menu: {
      itemColor: "#1C1C28",
      itemHoverColor: "#0063F7",
      itemSelectedColor: "#0063F7",
      itemSelectedBg: "rgba(62, 123, 250, 0.06)",
    },
    Button: {
      primaryShadow: "0 4px 8px rgba(96, 97, 112, 0.161)",
    },
    Card: {
      borderRadiusLG: 8,
    },
  },
};
```

---

## 9. 标书 AI 页面套用对照

| 产品页面 | 优先复用 |
|---|---|
| AppShell | Header / Sider / page-tabs / sider-help |
| 首页 | welcome-banner、section-header、stat-card、快捷入口用 team-card 变体 |
| 我的标书 | card + 表格（字色 text-secondary / meta） |
| 新建/表单页 | card 包裹；主按钮 btn-primary；链接色 brand-link |
| 工作区步骤 | 激活步 brand-primary；完成 success；失败 danger |
| 解析失败引导 | warning / danger Alert，按钮仍用 primary |
| 模型设置 | card-flat + list-row |
| 下拉「更多」 | dropdown-panel |

**明确不从稿面复用的：**

- 绝对定位百分比布局  
- 复杂人物插画矢量碎片（可换成简单 SVG/空状态图）  
- `mix-blend-mode: hue/overlay`（浏览器一致性差，统计卡直接用语义色即可）  
- 隐藏的顶栏业务导航（`visibility: hidden` 那一组）

---

## 10. 开发落地清单

1. 新建 `src/styles/tokens.css`，粘贴 §2  
2. 在入口 `import "./styles/tokens.css"`  
3. Ant Design 使用 §8 `bidTheme`  
4. 抽公共组件：`AppHeader` / `AppSider` / `SectionHeader` / `StatCard` / `PageCard`  
5. 禁止在业务页写死 `#3E7BFA` 等色值，一律 `var(--color-*)`  
6. 新页面先套 `color-bg-page` + `card`，再填内容  
7. **合入前过一遍 §1.1**：删掉一切 subtitle / 二次说明废话，页面保持干净  

---

## 11. 修订记录

| 版本 | 日期 | 说明 |
|---|---|---|
| V1.0 | 2026-08-06 | 从参考 CSS 稿提炼 token、组件规格与 Ant Design 映射 |
| V1.1 | 2026-08-06 | 新增 §1.1 文案与信息密度约束：禁止副标题/废话说明，强制干净整洁 |
