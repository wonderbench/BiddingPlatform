import { DatePicker, Form, Input, Radio, Select, Space, message } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useEffect, useState } from 'react';
import { ApiError } from '../../../api/client';
import { useEnterpriseProfile } from '../EnterpriseProfileContext';
import { FormActions } from '../components/FormActions';
import { ImageUploadBox } from '../components/ImageUploadBox';
import { SuffixedNumber } from '../components/SuffixedNumber';

const SUB_TABS = [
  { key: 'license', label: '营业执照' },
  { key: 'info', label: '企业信息' },
  { key: 'account', label: '开户信息' },
] as const;

type SubKey = (typeof SUB_TABS)[number]['key'];

function parseDate(value: unknown): Dayjs | undefined {
  if (!value || typeof value !== 'string') return undefined;
  const d = dayjs(value);
  return d.isValid() ? d : undefined;
}

function serializeValues(values: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = { ...values };
  for (const key of Object.keys(out)) {
    const v = out[key];
    if (dayjs.isDayjs(v)) {
      out[key] = v.toISOString();
    }
  }
  return out;
}

function hydrateValues(raw: Record<string, unknown> | undefined): Record<string, unknown> {
  if (!raw) return {};
  const out: Record<string, unknown> = { ...raw };
  for (const key of ['establishDate', 'registrationDate', 'businessEndDate']) {
    out[key] = parseDate(out[key]);
  }
  if (Array.isArray(out.safetyLicenseRange)) {
    out.safetyLicenseRange = (out.safetyLicenseRange as string[]).map((s) => parseDate(s));
  }
  return out;
}

export function BasicInfoTab() {
  const [sub, setSub] = useState<SubKey>('license');

  return (
    <div className="ent-basic">
      <div className="ent-subtabs">
        {SUB_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            className={`ent-subtab ${sub === t.key ? 'is-active' : ''}`}
            onClick={() => setSub(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {sub === 'license' ? <LicenseForm /> : null}
      {sub === 'info' ? <EnterpriseInfoForm /> : null}
      {sub === 'account' ? <AccountForm /> : null}
    </div>
  );
}

function LicenseForm() {
  const [form] = Form.useForm();
  const longTerm = Form.useWatch('isLongTerm', form);
  const { profile, saveBasicSection } = useEnterpriseProfile();

  useEffect(() => {
    const section = profile?.basic_json?.license;
    if (section && typeof section === 'object') {
      form.setFieldsValue(hydrateValues(section as Record<string, unknown>));
    }
  }, [profile, form]);

  const onFinish = async (values: Record<string, unknown>) => {
    try {
      await saveBasicSection('license', serializeValues(values));
      message.success('营业执照信息已保存');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    }
  };

  return (
    <Form
      form={form}
      layout="horizontal"
      labelCol={{ flex: '120px' }}
      wrapperCol={{ flex: 1 }}
      labelAlign="right"
      colon={false}
      initialValues={{ isLongTerm: 'limited', enterpriseName: '' }}
      className="ent-form"
      onFinish={(values) => void onFinish(values as Record<string, unknown>)}
    >
      <Form.Item label="营业执照" name="licenseImage">
        <ImageUploadBox label="营业执照" />
      </Form.Item>

      <div className="ent-form-grid">
        <Form.Item
          label="企业名称"
          name="enterpriseName"
          rules={[{ required: true, message: '请输入企业名称' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item
          label="统一信用代码"
          name="creditCode"
          rules={[{ required: true, message: '请输入统一信用代码' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>

        <Form.Item
          label="法定代表人"
          name="legalPerson"
          rules={[{ required: true, message: '请输入法定代表人' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="注册资金" name="registeredCapital">
          <SuffixedNumber placeholder="请输入内容" suffix="万元" min={0} />
        </Form.Item>

        <Form.Item
          label="企业性质"
          name="enterpriseNature"
          rules={[{ required: true, message: '请选择企业性质' }]}
        >
          <Select
            placeholder="请选择"
            allowClear
            options={[
              { value: '国有', label: '国有' },
              { value: '集体', label: '集体' },
              { value: '民营', label: '民营' },
              { value: '外资', label: '外资' },
              { value: '合资', label: '合资' },
              { value: '其他', label: '其他' },
            ]}
          />
        </Form.Item>
        <Form.Item
          label="企业注册地"
          name="registeredPlace"
          rules={[{ required: true, message: '请选择企业注册地' }]}
        >
          <Select
            placeholder="请选择"
            allowClear
            options={[
              { value: '北京市', label: '北京市' },
              { value: '上海市', label: '上海市' },
              { value: '广东省', label: '广东省' },
              { value: '浙江省', label: '浙江省' },
              { value: '江苏省', label: '江苏省' },
              { value: '其他', label: '其他' },
            ]}
          />
        </Form.Item>

        <Form.Item label="登记机关" name="registrationAuthority">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item
          label="注册地址"
          name="registeredAddress"
          rules={[{ required: true, message: '请输入注册地址' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>

        <Form.Item label="成立时间" name="establishDate">
          <DatePicker placeholder="选择日期" style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item label="登记日期" name="registrationDate">
          <DatePicker placeholder="选择日期" style={{ width: '100%' }} />
        </Form.Item>

        <Form.Item label="是否长期营业" name="isLongTerm">
          <Radio.Group>
            <Radio value="limited">有限期</Radio>
            <Radio value="long">长期</Radio>
          </Radio.Group>
        </Form.Item>
        <Form.Item label="营业截止时间" name="businessEndDate">
          <Space>
            <DatePicker
              placeholder="开始日期"
              disabled={longTerm === 'long'}
              style={{ width: 180 }}
            />
            <span className="ent-inline-hint">至长期</span>
          </Space>
        </Form.Item>

        <Form.Item label="企业邮箱" name="email">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="经营范围" name="businessScope">
          <Input.TextArea placeholder="请输入内容" rows={3} />
        </Form.Item>
      </div>

      <FormActions
        onReset={() => form.resetFields()}
        onSave={() => form.submit()}
      />
    </Form>
  );
}

function EnterpriseInfoForm() {
  const [form] = Form.useForm();
  const { profile, saveBasicSection } = useEnterpriseProfile();

  useEffect(() => {
    const section = profile?.basic_json?.info;
    if (section && typeof section === 'object') {
      form.setFieldsValue(hydrateValues(section as Record<string, unknown>));
    }
  }, [profile, form]);

  const onFinish = async (values: Record<string, unknown>) => {
    const serialized = serializeValues(values);
    if (Array.isArray(values.safetyLicenseRange)) {
      serialized.safetyLicenseRange = (values.safetyLicenseRange as Dayjs[]).map((d) =>
        d?.toISOString?.() ?? d,
      );
    }
    try {
      await saveBasicSection('info', serialized);
      message.success('企业信息已保存');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    }
  };

  return (
    <Form
      form={form}
      layout="horizontal"
      labelCol={{ flex: '130px' }}
      wrapperCol={{ flex: 1 }}
      labelAlign="right"
      colon={false}
      className="ent-form"
      onFinish={(values) => void onFinish(values as Record<string, unknown>)}
    >
      <div className="ent-form-grid">
        <Form.Item label="企业规模" name="scale">
          <Select
            placeholder="请选择"
            allowClear
            options={[
              { value: '大型', label: '大型' },
              { value: '中型', label: '中型' },
              { value: '小型', label: '小型' },
              { value: '微型', label: '微型' },
            ]}
          />
        </Form.Item>
        <Form.Item label="公司员工人数" name="employeeCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="行业分类" name="industry">
          <Select
            placeholder="请选择"
            allowClear
            options={[
              { value: '建筑工程', label: '建筑工程' },
              { value: '市政工程', label: '市政工程' },
              { value: '公路工程', label: '公路工程' },
              { value: '信息化', label: '信息化' },
              { value: '其他', label: '其他' },
            ]}
          />
        </Form.Item>
        <Form.Item label="高级职称人数" name="seniorCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="公司地址" name="companyAddress">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="中级职称人数" name="intermediateCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="公司网址" name="website">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="初级职称人数" name="juniorCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="企业联系电话" name="phone">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="技工人数" name="skilledCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="企业邮政编码" name="zipCode">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="项目经理人数" name="pmCount">
          <SuffixedNumber placeholder="请输入内容" suffix="人" suffixWidth={40} min={0} />
        </Form.Item>

        <Form.Item label="企业传真" name="fax">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="生产安全许可证" name="safetyLicenseRange">
          <DatePicker.RangePicker
            style={{ width: '100%' }}
            placeholder={['开始日期', '结束日期']}
          />
        </Form.Item>

        <Form.Item label="生产安全许可证" name="safetyLicenseImage">
          <ImageUploadBox />
        </Form.Item>
        <Form.Item label="组织架构" name="orgChart">
          <ImageUploadBox width={200} height={140} hint="">
            <div className="ent-upload-placeholder">
              <span>点击上传</span>
              <span className="ent-upload-hint-inline">只能上传jpg/jpeg/png文件</span>
            </div>
          </ImageUploadBox>
        </Form.Item>
      </div>

      <FormActions
        onReset={() => form.resetFields()}
        onSave={() => form.submit()}
      />
    </Form>
  );
}

function AccountForm() {
  const [form] = Form.useForm();
  const { profile, saveBasicSection } = useEnterpriseProfile();

  useEffect(() => {
    const section = profile?.basic_json?.account;
    if (section && typeof section === 'object') {
      form.setFieldsValue(section as Record<string, unknown>);
    }
  }, [profile, form]);

  const onFinish = async (values: Record<string, unknown>) => {
    try {
      await saveBasicSection('account', serializeValues(values));
      message.success('开户信息已保存');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    }
  };

  return (
    <Form
      form={form}
      layout="horizontal"
      labelCol={{ flex: '120px' }}
      wrapperCol={{ flex: 1 }}
      labelAlign="right"
      colon={false}
      className="ent-form"
      onFinish={(values) => void onFinish(values as Record<string, unknown>)}
    >
      <div className="ent-form-grid">
        <Form.Item label="开户名称" name="accountName">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item
          label="开户账号"
          name="accountNumber"
          rules={[{ required: true, message: '请输入开户账号' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>

        <Form.Item
          label="开户银行"
          name="bankName"
          rules={[{ required: true, message: '请输入开户银行' }]}
        >
          <Input placeholder="请输入内容" />
        </Form.Item>
        <Form.Item label="开户银行电话" name="bankPhone">
          <Input placeholder="请输入内容" />
        </Form.Item>

        <Form.Item label="开户银行地址" name="bankAddress">
          <Input placeholder="请输入内容" />
        </Form.Item>
        <div />

        <Form.Item
          label="开户附件"
          name="accountAttachment"
          rules={[{ required: true, message: '请上传开户附件' }]}
        >
          <ImageUploadBox>
            <div className="ent-upload-placeholder">
              <span>点击上传</span>
            </div>
          </ImageUploadBox>
        </Form.Item>
      </div>

      <FormActions
        onReset={() => form.resetFields()}
        onSave={() => form.submit()}
      />
    </Form>
  );
}
