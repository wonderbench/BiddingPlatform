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
import { ENT_EMPTY } from '../components/empty';
import { useEnterpriseProfile } from '../EnterpriseProfileContext';
import { usePersistedList } from '../usePersistedList';

export interface CertificateRow {
  id: string;
  code: string;
  name: string;
  attachment?: string;
  category: string;
  issueDate?: string;
  validDate?: string;
  status: string;
  authority?: string;
  validityType?: string;
}

const emptyFilters = {
  code: '',
  name: '',
  type: undefined as string | undefined,
};

export function CertificatesTab() {
  const { profile, saveCertificates } = useEnterpriseProfile();
  const [list, setList] = usePersistedList<CertificateRow>(
    profile?.certificates_json,
    saveCertificates,
  );
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState(emptyFilters);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<CertificateRow | null>(null);
  const [form] = Form.useForm();
  const validityType = Form.useWatch('validityType', form);

  const filtered = useMemo(() => {
    return list.filter((row) => {
      if (query.code && !row.code.includes(query.code)) return false;
      if (query.name && !row.name.includes(query.name)) return false;
      if (query.type && row.category !== query.type) return false;
      return true;
    });
  }, [list, query]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ validityType: 'limited', status: '有效' });
    setOpen(true);
  };

  const openEdit = (row: CertificateRow) => {
    setEditing(row);
    form.setFieldsValue({
      ...row,
      validityType: row.validityType || 'limited',
    });
    setOpen(true);
  };

  const columns = [
    {
      title: '序号',
      width: 64,
      render: (_: unknown, __: CertificateRow, index: number) => index + 1,
    },
    { title: '证书编号', dataIndex: 'code', width: 140, ellipsis: true },
    { title: '证书名称', dataIndex: 'name', width: 160, ellipsis: true },
    {
      title: '证书',
      dataIndex: 'attachment',
      width: 80,
      render: (v?: string) => (v ? '已上传' : '—'),
    },
    { title: '证书类别', dataIndex: 'category', width: 120 },
    { title: '发证日期', dataIndex: 'issueDate', width: 120 },
    { title: '有效日期', dataIndex: 'validDate', width: 120 },
    { title: '证书状态', dataIndex: 'status', width: 90 },
    {
      title: '操作',
      width: 140,
      fixed: 'right' as const,
      render: (_: unknown, row: CertificateRow) => (
        <Space>
          <Button type="link" style={{ padding: 0 }} onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title="确认删除该证书？"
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
          <span className="ent-filter-label">证书编号</span>
          <Input
            placeholder="请输入内容"
            value={filters.code}
            onChange={(e) => setFilters((f) => ({ ...f, code: e.target.value }))}
            allowClear
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">证书名称</span>
          <Input
            placeholder="请输入内容"
            value={filters.name}
            onChange={(e) => setFilters((f) => ({ ...f, name: e.target.value }))}
            allowClear
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">证书类型</span>
          <Select
            placeholder="请选择"
            allowClear
            value={filters.type}
            onChange={(v) => setFilters((f) => ({ ...f, type: v }))}
            options={[
              { value: '资质证书', label: '资质证书' },
              { value: '安全生产许可证', label: '安全生产许可证' },
              { value: 'ISO认证', label: 'ISO认证' },
              { value: '其他', label: '其他' },
            ]}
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
          新增证书
        </Button>
      </div>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={filtered}
        scroll={{ x: 1100 }}
        locale={{ emptyText: ENT_EMPTY }}
        pagination={filtered.length ? { pageSize: 10, showSizeChanger: false } : false}
      />

      <Modal
        title="资格证书"
        open={open}
        onCancel={() => setOpen(false)}
        width={720}
        destroyOnHidden
        footer={
          <Space>
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button
              type="primary"
              onClick={() => {
                form.validateFields().then((values) => {
                  const range = values.validRange as
                    | [import('dayjs').Dayjs, import('dayjs').Dayjs]
                    | undefined;
                  const issueDate = values.issueDate as
                    | import('dayjs').Dayjs
                    | undefined;
                  const row: CertificateRow = {
                    id: editing?.id || `c-${Date.now()}`,
                    code: values.code || '',
                    name: values.name,
                    category: values.category,
                    authority: values.authority,
                    validityType: values.validityType,
                    attachment: values.attachment,
                    status: values.status || '有效',
                    issueDate: issueDate
                      ? issueDate.format('YYYY-MM-DD')
                      : range?.[0]?.format('YYYY-MM-DD'),
                    validDate:
                      values.validityType === 'unlimited'
                        ? '长期'
                        : range?.[1]?.format('YYYY-MM-DD'),
                  };
                  if (editing) {
                    setList((prev) => prev.map((i) => (i.id === editing.id ? row : i)));
                    message.success('已更新');
                  } else {
                    setList((prev) => [row, ...prev]);
                    message.success('已新增');
                  }
                  setOpen(false);
                });
              }}
            >
              保存
            </Button>
          </Space>
        }
      >
        <Form form={form} layout="horizontal" labelCol={{ flex: '100px' }} colon={false}>
          <div className="ent-form-grid ent-form-grid-modal">
            <Form.Item label="证书名称" name="name" rules={[{ required: true }]}>
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item label="证书类别" name="category" rules={[{ required: true }]}>
              <Select
                placeholder="请选择"
                options={[
                  { value: '资质证书', label: '资质证书' },
                  { value: '安全生产许可证', label: '安全生产许可证' },
                  { value: 'ISO认证', label: 'ISO认证' },
                  { value: '其他', label: '其他' },
                ]}
              />
            </Form.Item>
            <Form.Item label="发证机关" name="authority">
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item label="证书编号" name="code">
              <Input placeholder="请输入内容" />
            </Form.Item>
          </div>

          <Form.Item label="有效期" name="validityType">
            <Radio.Group>
              <Radio value="limited">有限期</Radio>
              <Radio value="unlimited">无限期</Radio>
            </Radio.Group>
          </Form.Item>

          {validityType !== 'unlimited' ? (
            <Form.Item label="证书有效期" name="validRange">
              <DatePicker.RangePicker
                style={{ width: '100%' }}
                placeholder={['开始日期', '结束日期']}
              />
            </Form.Item>
          ) : null}

          <Form.Item label="证书附件" name="attachment">
            <ImageUploadBox>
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
