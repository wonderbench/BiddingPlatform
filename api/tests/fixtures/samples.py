"""脱敏招文样例：替代本机 data/files 落盘件，使 parse 回归在任意机器真跑。"""

from __future__ import annotations


def huangdai_md() -> str:
    """覆盖评分窗、概况章、双标段清单等断言。"""
    pad = "评分细则说明。评分档次对应分值。" * 200
    overview_pad = "招标书正文需求描述，含范围、标准与验收条款。" * 40
    boq1 = """<tr><td colspan="4"><p><strong>1、道路工程</strong></p></td><td colspan="2"></td></tr>
<tr><td>序号</td><td>项目名称</td><td>项目特征描述</td><td>计量单位</td><td>工程量</td><td>最高限价单价（元）</td></tr>
<tr><td colspan="6"><p>  道路沿线安全设施</p></td></tr>
<tr><td>1</td><td>标志板维修</td><td>路名牌维修、安装</td><td>块</td><td>46</td><td>231.20</td></tr>
""" + "".join(
        f"<tr><td>{i}</td><td>养护条目{i:03d}</td><td>特征</td><td>块</td><td>{i}</td><td>10.00</td></tr>"
        for i in range(2, 111)
    )
    boq2 = """<tr><td colspan="4"><p><strong>1、道路工程</strong></p></td><td colspan="2"></td></tr>
<tr><td>序号</td><td>项目名称</td><td>项目特征描述</td><td>计量单位</td><td>工程量</td><td>最高限价单价（元）</td></tr>
<tr><td colspan="6"><p>  道路沿线安全设施</p></td></tr>
<tr><td>1</td><td>标志板维修</td><td>路名牌维修、安装</td><td>块</td><td>10</td><td>200.00</td></tr>
""" + "".join(
        f"<tr><td>{i}</td><td>东桥条目{i:03d}</td><td>特征</td><td>块</td><td>{i}</td><td>10.00</td></tr>"
        for i in range(2, 111)
    )
    return f"""# 苏州市相城区政府采购

交叉引用请见第六章评分标准。

# **第四章招标书**

{overview_pad}

服务地点：黄埭镇。工期：12个月。

# **第五章合同主要条款**

附件1：2026年黄埭镇道路养护不得进入概况区。
标志板维修

本项目采购分为两个标段，投标人可以选择多个标段进行投标，中标标段数量不超过一个。
1、第一标段（黄埭片区）：详见附件1。
2、第二标段（东桥片区）：详见附件2。
第一标段（黄埭片区）：人民币壹佰元（￥：100.00）
第二标段（东桥片区）：人民币贰佰元（￥：200.00）

**附件1：某某（黄埭片区）清单及单价最高限价**
<table>
{boq1}
</table>

**附件2：某某（东桥片区）清单及单价最高限价**
<table>
{boq2}
</table>

# 第六章评分标准

了解程度
得6分。得4分。得2分。
{pad}
"""


def supervision_xj_md() -> str:
    return """# 乌鲁木齐市工程监理服务招标文件

项目名称：某道路工程监理服务
项目编号：SJX-2026-677
采购人：乌鲁木齐市道路监测中心
建设地点：乌鲁木齐市
服务期限：12个月
预算金额：444600元
工程监理服务。

## 招标公告

采购人：乌鲁木齐市道路监测中心。

# 第四章 采购需求

服务内容：工程监理、旁站与巡视。建设地点乌鲁木齐。检查对象为在建工程实体质量与资料。
采购需求正文需覆盖范围、标准、验收与安全要求。
"""


def jiangsu_overview_md() -> str:
    return """# 投标邀请

## 第四章 项目需求

检查对象为农村公路。
付款方式：按进度支付。
采购需求正文。

# 第五章 评审

提交最后报价不得进入概况区。
"""


def mineru_toc_md() -> str:
    return """**总目录**

第一章投标邀请函\t3
第二章投标人须知\t8
第三章投标文件格式\t22
第四章招标书\t30

# **第一章投标邀请函**

1、总预算金额最高限价：人民币壹佰万元。

# **第二章投标人须知**

正文。

# **第三章投标文件格式**

正文。

# **第四章招标书**

正文。
"""


HUANGDAI_MD = huangdai_md()
SUPERVISION_XJ_MD = supervision_xj_md()
JIANGSU_MD = jiangsu_overview_md()
TOC_MD = mineru_toc_md()
