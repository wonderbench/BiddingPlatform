import { PlusOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import {
  Button,
  Form,
  Input,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Table,
  Upload,
  message,
} from 'antd';
import { useMemo, useState } from 'react';
import { ImageUploadBox } from '../components/ImageUploadBox';
import { ENT_EMPTY } from '../components/empty';
import { useEnterpriseProfile } from '../useEnterpriseProfile';
import { usePersistedList } from '../usePersistedList';

export interface PersonnelRow {
  id: string;
  name: string;
  idCard: string;
  gender: string;
  phone: string;
  position: string;
  isLegal: string;
  status: string;
  affiliation: string;
  socialSecurity?: string;
  certificates?: string;
}

const emptyFilters = {
  name: '',
  affiliation: undefined as string | undefined,
  status: undefined as string | undefined,
  isLegal: undefined as string | undefined,
};

export function PersonnelTab() {
  const { profile, savePersonnel } = useEnterpriseProfile();
  const [list, setList] = usePersistedList<PersonnelRow>(profile?.personnel_json, savePersonnel);
  const [filters, setFilters] = useState(emptyFilters);
  const [query, setQuery] = useState(emptyFilters);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<PersonnelRow | null>(null);
  const [form] = Form.useForm();

  const filtered = useMemo(() => {
    return list.filter((row) => {
      if (query.name && !row.name.includes(query.name)) return false;
      if (query.affiliation && row.affiliation !== query.affiliation) return false;
      if (query.status && row.status !== query.status) return false;
      if (query.isLegal && row.isLegal !== query.isLegal) return false;
      return true;
    });
  }, [list, query]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      isLegal: '否',
      affiliation: '注册类',
      status: '在职',
      gender: '男',
    });
    setOpen(true);
  };

  const openEdit = (row: PersonnelRow) => {
    setEditing(row);
    form.setFieldsValue(row);
    setOpen(true);
  };

  const columns = [
    {
      title: '序号',
      width: 64,
      render: (_: unknown, __: PersonnelRow, index: number) => index + 1,
    },
    { title: '姓名', dataIndex: 'name', width: 100 },
    { title: '身份证号', dataIndex: 'idCard', width: 180, ellipsis: true },
    { title: '性别', dataIndex: 'gender', width: 64 },
    { title: '联系电话', dataIndex: 'phone', width: 130 },
    { title: '职务', dataIndex: 'position', width: 100 },
    { title: '是否法人', dataIndex: 'isLegal', width: 90 },
    { title: '人员状态', dataIndex: 'status', width: 90 },
    { title: '人员归属', dataIndex: 'affiliation', width: 100 },
    {
      title: '社保资料',
      dataIndex: 'socialSecurity',
      width: 90,
      render: (v?: string) => (v ? '已上传' : '—'),
    },
    {
      title: '证书资料',
      dataIndex: 'certificates',
      width: 90,
      render: (v?: string) => (v ? '已上传' : '—'),
    },
    {
      title: '操作',
      width: 140,
      fixed: 'right' as const,
      render: (_: unknown, row: PersonnelRow) => (
        <Space>
          <Button type="link" style={{ padding: 0 }} onClick={() => openEdit(row)}>
            编辑
          </Button>
          <Popconfirm
            title="确认删除该人员？"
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
          <span className="ent-filter-label">姓名</span>
          <Input
            placeholder="请输入内容"
            value={filters.name}
            onChange={(e) => setFilters((f) => ({ ...f, name: e.target.value }))}
            allowClear
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">人员归属</span>
          <Select
            placeholder="请选择"
            allowClear
            value={filters.affiliation}
            onChange={(v) => setFilters((f) => ({ ...f, affiliation: v }))}
            options={[
              { value: '注册类', label: '注册类' },
              { value: '岗位类', label: '岗位类' },
              { value: '三类人', label: '三类人' },
            ]}
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">人员状态</span>
          <Select
            placeholder="请选择"
            allowClear
            value={filters.status}
            onChange={(v) => setFilters((f) => ({ ...f, status: v }))}
            options={[
              { value: '在职', label: '在职' },
              { value: '离职', label: '离职' },
              { value: '停用', label: '停用' },
            ]}
          />
        </div>
        <div className="ent-filter-item">
          <span className="ent-filter-label">是否法人</span>
          <Select
            placeholder="请选择"
            allowClear
            value={filters.isLegal}
            onChange={(v) => setFilters((f) => ({ ...f, isLegal: v }))}
            options={[
              { value: '是', label: '是' },
              { value: '否', label: '否' },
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
          新增人员
        </Button>
      </div>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={filtered}
        scroll={{ x: 1400 }}
        locale={{ emptyText: ENT_EMPTY }}
        pagination={filtered.length ? { pageSize: 10, showSizeChanger: false } : false}
      />

      <Modal
        title="人员信息"
        open={open}
        onCancel={() => setOpen(false)}
        width={720}
        destroyOnHidden
        footer={
          <Space>
            <Button onClick={() => setOpen(false)}>取消</Button>
            <Button
              type="primary"
              onClick={async () => {
                const values = await form.validateFields().catch(() => null);
                if (!values) return;
                if (editing) {
                  setList((prev) =>
                    prev.map((i) => (i.id === editing.id ? { ...i, ...values } : i)),
                  );
                  message.success('已更新');
                } else {
                  setList((prev) => [
                    {
                      id: `p-${Date.now()}`,
                      ...values,
                    },
                    ...prev,
                  ]);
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
          <Form.Item label="身份证照片">
            <div className="ent-idcard-row">
              <ImageUploadBox label="身份证人像面" width={160} height={100} hint="" />
              <ImageUploadBox label="身份证国徽面" width={160} height={100} hint="" />
            </div>
          </Form.Item>

          <div className="ent-form-grid ent-form-grid-modal">
            <Form.Item
              label="身份证号码"
              name="idCard"
              rules={[{ required: true, message: '请输入身份证号码' }]}
            >
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item
              label="姓名"
              name="name"
              rules={[{ required: true, message: '请输入姓名' }]}
            >
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item label="联系方式" name="phone">
              <Input placeholder="请输入内容" />
            </Form.Item>
            <Form.Item
              label="职务"
              name="position"
              rules={[{ required: true, message: '请选择职务' }]}
            >
              <Select
                placeholder="请选择"
                options={[
                  { value: '项目经理', label: '项目经理' },
                  { value: '技术负责人', label: '技术负责人' },
                  { value: '安全员', label: '安全员' },
                  { value: '施工员', label: '施工员' },
                  { value: '其他', label: '其他' },
                ]}
              />
            </Form.Item>
          </div>

          <Form.Item label="详细" name="detail">
            <Input.TextArea rows={3} placeholder="请输入内容" />
          </Form.Item>

          <div className="ent-form-grid ent-form-grid-modal">
            <Form.Item
              label="是否法人"
              name="isLegal"
              rules={[{ required: true }]}
            >
              <Radio.Group>
                <Radio value="否">否</Radio>
                <Radio value="是">是</Radio>
              </Radio.Group>
            </Form.Item>
            <Form.Item
              label="人员归属"
              name="affiliation"
              rules={[{ required: true }]}
            >
              <Radio.Group>
                <Radio value="注册类">注册类</Radio>
                <Radio value="岗位类">岗位类</Radio>
                <Radio value="三类人">三类人</Radio>
              </Radio.Group>
            </Form.Item>
            <Form.Item label="人员状态" name="status">
              <Radio.Group>
                <Radio value="在职">在职</Radio>
                <Radio value="离职">离职</Radio>
                <Radio value="停用">停用</Radio>
              </Radio.Group>
            </Form.Item>
            <Form.Item label="性别" name="gender">
              <Radio.Group>
                <Radio value="男">男</Radio>
                <Radio value="女">女</Radio>
              </Radio.Group>
            </Form.Item>
          </div>

          <Form.Item label="社保资料" name="socialSecurity">
            <Upload beforeUpload={() => false} maxCount={1}>
              <Button>上传社保资料</Button>
            </Upload>
          </Form.Item>
          <Form.Item label="证书资料" name="certificates">
            <Upload beforeUpload={() => false} maxCount={5}>
              <Button>上传证书资料</Button>
            </Upload>
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
