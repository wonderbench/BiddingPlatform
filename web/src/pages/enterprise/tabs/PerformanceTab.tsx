import { PlusOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import {
  Button,
  DatePicker,
  Form,
  Input,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Table,
  message,
} from 'antd';
import { useMemo, useState } from 'react';
import { ImageUploadBox } from '../components/ImageUploadBox';
import { SuffixedNumber } from '../components/SuffixedNumber';
import { ENT_EMPTY } from '../components/empty';
import { useEnterpriseProfile } from '../useEnterpriseProfile';
import { usePersistedList } from '../usePersistedList';

export interface PerformanceRow {
  id: string;
  projectCode: string;
  projectName: string;
  contractAmount?: number;
  constructionUnit: string;
  projectLeader?: string;
  techLeader?: string;
  category?: string;
}

const emptyFilters = {
  projectCode: '',
  projectName: '',
};

export function PerformanceTab() {
  const { profile, savePerformance } = useEnterpriseProfile();
  const [list, setList] = usePersistedList<PerformanceRow>(
    profile?.performance_json,
    savePerformance,
  );
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState(emptyFilters);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<PerformanceRow | null>(null);
  const [form] = Form.useForm();

  const filtered = useMemo(() => {
    return list.filter((row) => {
      if (query.projectCode && !row.projectCode.includes(query.projectCode)) return false;
      if (query.projectName && !row.projectName.includes(query.projectName)) return false;
      return true;
    });
  }, [list, query]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ projectStatus: '施工' });
    setOpen(true);
  };

  const openEdit = (row: PerformanceRow) => {
    setEditing(row);
    form.setFieldsValue(row);
    setOpen(true);
  };

  const columns = [
    {
      title: '序号',
      width: 64,
      render: (_: unknown, __: PerformanceRow, index: number) => index + 1,
    },
    { title: '项目编号', dataIndex: 'projectCode', width: 140, ellipsis: true },
    { title: '项目名称', dataIndex: 'projectName', width: 180, ellipsis: true },
    {
      title: '合同金额',
      dataIndex: 'contractAmount',
      width: 120,
      render: (v?: number) => (v != null ? `${v} 万元` : '—'),
    },
    { title: '建设单位名称', dataIndex: 'constructionUnit', width: 160, ellipsis: true },
    { title: '项目负责人', dataIndex: 'projectLeader', width: 110 },
    { title: '技术负责人', dataIndex: 'techLeader', width: 110 },
    { title: '业绩分类', dataIndex: 'category', width: 110 },
    {
      title: '操作',
      width: 140,
      fixed: 'right' as const,
      render: (_: unknown, row: PerformanceRow) => (
        <Space>
          <Button type="link" style={{ padding: 0 }} onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title="确认删除该业绩？"
            onConfirm={() => {
              setList((prev) => prev.filter((i) => i.id !== row.id));
              message.success('已删除');
            }}
          >
            <Button type="link" danger style={{ padding: 0 }}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div className="ent-list-page">
      <div className="ent-filter-bar">
        <div className="ent-filter-item">
          <span className="ent-filter-label">项目编号</span>
          <Input
            placeholder="请输入内容"
            value={filters.projectCode}
            onChange={(e) => setFilters((f) => ({ ...f, projectCode: e.target.value }))}
            allowClear
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">项目名称</span>
          <Input
            placeholder="请输入内容"
            value={filters.projectName}
            onChange={(e) => setFilters((f) => ({ ...f, projectName: e.target.value }))}
            allowClear
          />
        </div>
        <Space>
          <Button
            type="primary"
            icon={<SearchOutlined />}
            onClick={() => setQuery({ ...filters })}
          >
            查询
          </Button>
          <Button
            icon={<ReloadOutlined />}
            onClick={() => {
              setFilters(emptyFilters);
              setQuery(emptyFilters);
            }}
          >
            重置
          </Button>
        </Space>
      </div>

      <div className="ent-list-actions">
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新增业绩
        </Button>
      </div>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={filtered}
        scroll={{ x: 1200 }}
        locale={{ emptyText: ENT_EMPTY }}
        pagination={filtered.length ? { pageSize: 10, showSizeChanger: false } : false}
      />

      <Modal
        title="企业业绩"
        open={open}
        onCancel={() => setOpen(false)}
        width={900}
        destroyOnHidden
        footer={
          <Space>
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button
              type="primary"
              onClick={async () => {
                const values = await form.validateFields().catch(() => null);
                if (!values) return;
                const row: PerformanceRow = {
                  id: editing?.id || `pf-${Date.now()}`,
                  projectCode: values.projectCode || '',
                  projectName: values.projectName,
                  contractAmount: values.contractAmount,
                  constructionUnit: values.constructionUnit,
                  projectLeader: values.projectLeader,
                  techLeader: values.techLeader,
                  category: values.category,
                };
                if (editing) {
                  setList((prev) => prev.map((i) => (i.id === editing.id ? row : i)));
                  message.success('已更新');
                } else {
                  setList((prev) => [row, ...prev]);
                  message.success('已新增');
                }
                setOpen(false);
              }}
            >
              保存
            </Button>
          </Space>
        }
      >
        <Form
          form={form}
          layout="horizontal"
          labelCol={{ flex: '140px' }}
          colon={false}
          className="ent-modal-form"
        >
          <div className="ent-form-grid ent-form-grid-modal">
            <Form.Item label="招标项目编号" name="projectCode">
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item
              label="招标项目名称"
              name="projectName"
              rules={[{ required: true, message: '请输入招标项目名称' }]}
            >
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item label="项目所在地" name="location">
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item label="业绩分类" name="category">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item
              label="建设单位名称"
              name="constructionUnit"
              rules={[{ required: true, message: '请输入建设单位名称' }]}
            >
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item label="建设单位联系人" name="unitContact">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item label="开工日期-竣工日期" name="dateRange">
              <DatePicker.RangePicker
                style={{ width: '100%' }}
                placeholder={['开始日期', '结束日期']}
              />
            </Form.Item>
            <Form.Item label="建设单位联系电话" name="unitPhone">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item
              label="项目状态"
              name="projectStatus"
              rules={[{ required: true }]}
            >
              <Radio.Group>
                <Radio value="施工">施工</Radio>
                <Radio value="未验">未验</Radio>
                <Radio value="已验">已验</Radio>
              </Radio.Group>
            </Form.Item>
            <Form.Item label="竣工备案/验收编号" name="acceptanceNo">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item label="招标金额" name="tenderAmount">
              <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
            </Form.Item>
            <Form.Item label="中标金额" name="winAmount">
              <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
            </Form.Item>

            <Form.Item
              label="合同金额"
              name="contractAmount"
              rules={[{ required: true, message: '请输入合同金额' }]}
            >
              <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
            </Form.Item>
            <Form.Item label="结算金额" name="settleAmount">
              <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
            </Form.Item>

            <Form.Item label="实际面积" name="area">
              <SuffixedNumber
                placeholder="请输入内容"
                suffix="平方米"
                suffixWidth={72}
                min={0}
              />
            </Form.Item>
            <Form.Item label="工程质量" name="quality">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item label="工程造价" name="cost">
              <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
            </Form.Item>
            <Form.Item label="其他工程特征指标" name="otherIndicators">
              <Input placeholder="请输入内容" />
            </Form.Item>

            <Form.Item label="项目负责人" name="projectLeader">
              <Select
                placeholder="请选择"
                allowClear
                options={[
                  { value: '张三', label: '张三' },
                  { value: '李四', label: '李四' },
                  { value: '王五', label: '王五' },
                ]}
              />
            </Form.Item>
            <Form.Item label="技术负责人" name="techLeader">
              <Select
                placeholder="请选择"
                allowClear
                options={[
                  { value: '张三', label: '张三' },
                  { value: '李四', label: '李四' },
                  { value: '王五', label: '王五' },
                ]}
              />
            </Form.Item>
          </div>

          <Form.Item label="备注" name="remark" labelCol={{ flex: '140px' }}>
            <Input.TextArea rows={2} placeholder="请输入内容" />
          </Form.Item>

          <Form.Item label="中标结果通知书" name="awardNotice" labelCol={{ flex: '140px' }}>
            <ImageUploadBox
              accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
              hint="只能上传jpg/jpeg/png/pdf文件"
            >
              <div className="ent-upload-placeholder">
                <span>点击上传</span>
              </div>
            </ImageUploadBox>
          </Form.Item>

          <div className="ent-form-grid ent-form-grid-modal">
            <Form.Item
              label="合同或委托书"
              name="contractFile"
              rules={[{ required: true, message: '请上传合同或委托书' }]}
            >
              <ImageUploadBox
                accept=".pdf,application/pdf"
                maxSizeMb={50}
                hint="只能上传pdf文件，且不超过50Mb"
              >
                <div className="ent-upload-placeholder">
                  <span>点击上传</span>
                </div>
              </ImageUploadBox>
            </Form.Item>
            <Form.Item label="验收报告" name="acceptanceReport">
              <ImageUploadBox
                accept=".pdf,application/pdf"
                maxSizeMb={50}
                hint="只能上传pdf文件，且不超过50Mb"
              >
                <div className="ent-upload-placeholder">
                  <span>点击上传</span>
                </div>
              </ImageUploadBox>
            </Form.Item>
          </div>
        </Form>
      </Modal>
    </div>
  );
}
