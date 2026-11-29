import { PlusOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import {
  Button,
  DatePicker,
  Form,
  Input,
  Modal,
  Popconfirm,
  Radio,
  Space,
  Table,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import { ImageUploadBox } from '../components/ImageUploadBox';
import { ENT_EMPTY } from '../components/empty';
import { useEnterpriseProfile } from '../useEnterpriseProfile';
import { usePersistedList } from '../usePersistedList';

export interface FinanceRow {
  id: string;
  time: string;
  category: string;
  name: string;
  createdAt: string;
  attachment?: string;
  remark?: string;
}

const emptyFilters = {
  year: null as dayjs.Dayjs | null,
};

export function FinanceTab() {
  const { profile, saveFinance } = useEnterpriseProfile();
  const [list, setList] = usePersistedList<FinanceRow>(profile?.finance_json, saveFinance);
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState(emptyFilters);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<FinanceRow | null>(null);
  const [form] = Form.useForm();

  const filtered = useMemo(() => {
    return list.filter((row) => {
      if (query.year && !row.time.startsWith(String(query.year.year()))) return false;
      return true;
    });
  }, [list, query]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ category: '财务审计报告' });
    setOpen(true);
  };

  const openEdit = (row: FinanceRow) => {
    setEditing(row);
    form.setFieldsValue({
      ...row,
      time: row.time ? dayjs(row.time) : undefined,
    });
    setOpen(true);
  };

  const columns = [
    {
      title: '序号',
      width: 64,
      render: (_: unknown, __: FinanceRow, index: number) => index + 1,
    },
    { title: '时间', dataIndex: 'time', width: 120 },
    { title: '类别', dataIndex: 'category', width: 160 },
    { title: '财务信息名称', dataIndex: 'name', ellipsis: true },
    { title: '录入时间', dataIndex: 'createdAt', width: 160 },
    {
      title: '附件',
      dataIndex: 'attachment',
      width: 90,
      render: (v?: string) => (v ? '已上传' : '—'),
    },
    { title: '备注', dataIndex: 'remark', width: 140, ellipsis: true },
    {
      title: '操作',
      width: 140,
      fixed: 'right' as const,
      render: (_: unknown, row: FinanceRow) => (
        <Space>
          <Button type="link" style={{ padding: 0 }} onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title="确认删除该财务信息？"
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
          <span className="ent-filter-label">年度</span>
          <DatePicker
            picker="year"
            placeholder="选择年份"
            value={filters.year}
            onChange={(v) => setFilters({ year: v })}
            allowClear
            style={{ width: 180 }}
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
          新增财务信息
        </Button>
      </div>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={filtered}
        scroll={{ x: 1000 }}
        locale={{ emptyText: ENT_EMPTY }}
        pagination={filtered.length ? { pageSize: 10, showSizeChanger: false } : false}
      />

      <Modal
        title="财务信息"
        open={open}
        onCancel={() => setOpen(false)}
        width={560}
        destroyOnHidden
        footer={
          <Space>
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button
              type="primary"
              onClick={async () => {
                const values = await form.validateFields().catch(() => null);
                if (!values) return;
                const time = values.time as dayjs.Dayjs;
                const row: FinanceRow = {
                  id: editing?.id || `f-${Date.now()}`,
                  category: values.category,
                  name: values.name,
                  time: time.format('YYYY-MM-DD'),
                  remark: values.remark,
                  attachment: values.attachment,
                  createdAt: editing?.createdAt || dayjs().format('YYYY-MM-DD HH:mm'),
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
        <Form form={form} layout="vertical" className="ent-modal-form">
          <Form.Item
            label="财务信息类别"
            name="category"
            rules={[{ required: true, message: '请选择财务信息类别' }]}
          >
            <Radio.Group>
              <Radio value="财务审计报告">财务审计报告</Radio>
              <Radio value="缴纳税收证明">缴纳税收证明</Radio>
              <Radio value="缴纳社保证明">缴纳社保证明</Radio>
            </Radio.Group>
          </Form.Item>
          <Form.Item
            label="财务信息名称"
            name="name"
            rules={[{ required: true, message: '请输入财务信息名称' }]}
          >
            <Input placeholder="请输入内容" />
          </Form.Item>
          <Form.Item
            label="时间"
            name="time"
            rules={[{ required: true, message: '请选择时间' }]}
          >
            <DatePicker placeholder="选择日期" style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input placeholder="请输入内容" />
          </Form.Item>
          <Form.Item
            label="附件"
            name="attachment"
            rules={[{ required: true, message: '请上传附件' }]}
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
        </Form>
      </Modal>
    </div>
  );
}
