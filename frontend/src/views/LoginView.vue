<script setup lang="ts">
/**
 * 登录页：品牌区 + 登录表单 + 演示账号一键填入。
 * 登录成功写入 token（localStorage: ai_platform_token）与用户信息，随后进入 /store
 * （若因登录过期被重定向而来，则回到 redirect 指定的站内页面）。
 */
import { computed, nextTick, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import { login } from '../auth'
import { getErrorMessage } from '../api'
import { toast } from '../toast'

interface DemoAccount {
  employee_no: string
  password: string
  name: string
  role: string
  tone: string
  icon: string
  desc: string
}

const demoAccounts: DemoAccount[] = [
  {
    employee_no: 'E0001',
    password: 'Admin@123',
    name: '平台管理员',
    role: '平台管理员',
    tone: 'blue',
    icon: 'shield',
    desc: '用户、模型与 MCP 全部权限',
  },
  {
    employee_no: 'E0002',
    password: 'Admin@123',
    name: '内容管理员',
    role: '内容管理员',
    tone: 'violet',
    icon: 'edit',
    desc: '内容管理与公开智能体维护',
  },
  {
    employee_no: 'E1001',
    password: 'User@123',
    name: '张三',
    role: '普通用户',
    tone: 'teal',
    icon: 'user',
    desc: '对话、个人智能体与技能',
  },
]

const route = useRoute()
const router = useRouter()

const form = reactive({ employee_no: '', password: '' })
const fieldErrors = reactive({ employee_no: '', password: '' })
const showPassword = ref(false)
const submitting = ref(false)
const errorText = ref('')
const employeeInput = ref<HTMLInputElement | null>(null)
const passwordInput = ref<HTMLInputElement | null>(null)
const submitBtn = ref<HTMLButtonElement | null>(null)

const activeDemo = computed(
  () =>
    demoAccounts.find(
      (item) =>
        item.employee_no.toLowerCase() === form.employee_no.trim().toLowerCase() &&
        item.password === form.password,
    )?.employee_no ?? '',
)

function clearErrors(): void {
  errorText.value = ''
  fieldErrors.employee_no = ''
  fieldErrors.password = ''
}

function fillDemo(account: DemoAccount): void {
  form.employee_no = account.employee_no
  form.password = account.password
  clearErrors()
  toast.info(`已填入演示账号 ${account.employee_no}（${account.role}），点击“登录工作台”继续`)
  void nextTick(() => {
    submitBtn.value?.focus()
  })
}

function safeRedirect(value: unknown): string | null {
  if (typeof value !== 'string') return null
  if (!value.startsWith('/') || value.startsWith('//')) return null
  if (value.startsWith('/login')) return null
  return value
}

async function handleSubmit(): Promise<void> {
  if (submitting.value) return
  clearErrors()
  const employeeNo = form.employee_no.trim()
  if (!employeeNo) {
    fieldErrors.employee_no = '请输入员工编号'
  }
  if (!form.password) {
    fieldErrors.password = '请输入密码'
  }
  if (fieldErrors.employee_no || fieldErrors.password) {
    if (fieldErrors.employee_no) employeeInput.value?.focus()
    else passwordInput.value?.focus()
    return
  }

  submitting.value = true
  try {
    const user = await login(employeeNo, form.password)
    toast.success(`欢迎回来，${user.name}`)
    const redirect = safeRedirect(route.query.redirect)
    await router.replace(redirect ?? '/store')
  } catch (error) {
    errorText.value = getErrorMessage(error, '登录失败，请检查员工编号与密码后重试')
    passwordInput.value?.focus()
    passwordInput.value?.select()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-page-orb orb-one" aria-hidden="true"></div>
    <div class="login-page-orb orb-two" aria-hidden="true"></div>
    <div class="login-grid-lines" aria-hidden="true"></div>

    <div class="login-shell">
      <!-- 左侧品牌区 -->
      <section class="login-brand" aria-label="平台介绍">
        <div class="brand-orb brand-orb-a" aria-hidden="true"></div>
        <div class="brand-orb brand-orb-b" aria-hidden="true"></div>
        <div class="brand-pattern" aria-hidden="true"></div>

        <div class="login-brand-top">
          <span class="login-logo"><Icon name="sparkles" :size="23" /></span>
          <div class="login-brand-title">
            <strong>企业 AI 工作台</strong>
            <span>ENTERPRISE AI WORKSPACE</span>
          </div>
        </div>

        <div class="login-brand-main">
          <span class="login-kicker">
            <Icon name="sparkles" :size="13" />
            智能工作，从这里开始
          </span>
          <h1>让 AI 成为每一位员工的<br />日常工作伙伴</h1>
          <p class="login-slogan">
            统一接入智能体、技能组件与业务数据，在安全、可控、可追溯的环境中，把重复工作交给 AI，
            把时间留给更有价值的判断与协作。
          </p>

          <ul class="login-features">
            <li>
              <span class="feature-icon"><Icon name="sparkles" :size="16" /></span>
              <div>
                <strong>智能体广场</strong>
                <span>发现并复用团队沉淀的 AI 助手，一键开启对话</span>
              </div>
            </li>
            <li>
              <span class="feature-icon"><Icon name="layers" :size="16" /></span>
              <div>
                <strong>技能组件与 MCP 工具</strong>
                <span>文档生成、数据分析、业务查询，在对话中直接交付结果</span>
              </div>
            </li>
            <li>
              <span class="feature-icon"><Icon name="shield" :size="16" /></span>
              <div>
                <strong>用量透明，权限可控</strong>
                <span>按账号统计 token 用量，管理员统一管理模型与成员</span>
              </div>
            </li>
          </ul>

          <div class="login-preview" aria-hidden="true">
            <div class="preview-head">
              <span class="preview-live"></span>
              对话工作台预览
              <span class="preview-tag">流式生成</span>
            </div>
            <div class="preview-bubble preview-user">帮我整理本月业务报告，并生成一份可下载的文档。</div>
            <div class="preview-tool">
              <span class="preview-tool-icon"><Icon name="layers" :size="12" /></span>
              文档生成
              <span class="preview-tool-status"><Icon name="check" :size="11" /> 已完成</span>
            </div>
            <div class="preview-bubble preview-assistant">
              已整理本月摘要、关键指标与待确认事项，《月度业务报告》已生成，可直接下载。
            </div>
          </div>
        </div>

        <div class="login-brand-foot">
          <span><span class="brand-foot-dot"></span>内部系统 · 仅限授权员工使用</span>
          <span class="brand-version">v0.1.0</span>
        </div>
      </section>

      <!-- 右侧登录表单 -->
      <section class="login-panel">
        <div class="login-panel-inner">
          <div class="login-heading">
            <span class="login-eyebrow">欢迎回来</span>
            <h2>登录工作空间</h2>
            <p>使用员工编号与密码登录，继续与你的 AI 助手协作。</p>
          </div>

          <form class="login-form" novalidate @submit.prevent="handleSubmit">
            <div class="field">
              <label class="form-label" for="login-employee">
                员工编号 <span class="req">*</span>
              </label>
              <div class="input-icon-wrap">
                <span class="input-icon"><Icon name="user" :size="17" /></span>
                <input
                  id="login-employee"
                  ref="employeeInput"
                  v-model="form.employee_no"
                  class="input"
                  :class="{ invalid: fieldErrors.employee_no }"
                  type="text"
                  name="employee_no"
                  placeholder="请输入员工编号，例如 E1001"
                  autocomplete="username"
                  autocapitalize="characters"
                  spellcheck="false"
                  :aria-invalid="!!fieldErrors.employee_no"
                  @input="clearErrors"
                />
              </div>
              <p v-if="fieldErrors.employee_no" class="form-error" role="alert">
                <Icon name="alert" :size="12" />{{ fieldErrors.employee_no }}
              </p>
            </div>

            <div class="field">
              <label class="form-label" for="login-password">
                密码 <span class="req">*</span>
              </label>
              <div class="input-icon-wrap">
                <span class="input-icon"><Icon name="lock" :size="17" /></span>
                <input
                  id="login-password"
                  ref="passwordInput"
                  v-model="form.password"
                  class="input has-right-icon"
                  :class="{ invalid: fieldErrors.password }"
                  :type="showPassword ? 'text' : 'password'"
                  name="password"
                  placeholder="请输入登录密码"
                  autocomplete="current-password"
                  :aria-invalid="!!fieldErrors.password"
                  @input="clearErrors"
                />
                <button
                  type="button"
                  class="input-icon-right"
                  :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                  :title="showPassword ? '隐藏密码' : '显示密码'"
                  @click="showPassword = !showPassword"
                >
                  <Icon :name="showPassword ? 'eye-off' : 'eye'" :size="17" />
                </button>
              </div>
              <p v-if="fieldErrors.password" class="form-error" role="alert">
                <Icon name="alert" :size="12" />{{ fieldErrors.password }}
              </p>
            </div>

            <div v-if="errorText" class="alert alert-error login-error" role="alert">
              <span class="alert-icon"><Icon name="alert" :size="16" /></span>
              <span class="alert-body">{{ errorText }}</span>
            </div>

            <button
              ref="submitBtn"
              type="submit"
              class="btn btn-primary btn-lg btn-block login-submit"
              :disabled="submitting"
            >
              <span v-if="submitting" class="spinner spinner-sm spinner-on-primary" aria-hidden="true"></span>
              {{ submitting ? '正在登录…' : '登录工作台' }}
              <Icon v-if="!submitting" name="arrow-right" :size="17" />
            </button>
          </form>

          <div class="login-divider"><span>演示账号 · 点击一键填入</span></div>

          <div class="demo-list">
            <button
              v-for="account in demoAccounts"
              :key="account.employee_no"
              type="button"
              class="demo-account"
              :class="[`tone-${account.tone}`, { active: activeDemo === account.employee_no }]"
              :aria-label="`填入演示账号 ${account.employee_no} ${account.name}`"
              @click="fillDemo(account)"
            >
              <span class="demo-avatar"><Icon :name="account.icon" :size="16" /></span>
              <span class="demo-main">
                <span class="demo-line">
                  <strong>{{ account.name }}</strong>
                  <span class="demo-role">{{ account.role }}</span>
                  <span v-if="activeDemo === account.employee_no" class="demo-filled">
                    <Icon name="check" :size="11" /> 已填入
                  </span>
                </span>
                <span class="demo-cred">
                  <code>{{ account.employee_no }}</code>
                  <span class="cred-sep">/</span>
                  <code>{{ account.password }}</code>
                  <span class="demo-desc">{{ account.desc }}</span>
                </span>
              </span>
              <span class="demo-arrow"><Icon name="arrow-right" :size="15" /></span>
            </button>
          </div>

          <p class="login-foot-note">
            <Icon name="lock" :size="13" />
            账号由平台管理员统一创建与维护；如无法登录，请联系信息技术部。
          </p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  position: relative;
  min-height: 100vh;
  min-height: 100dvh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 34px 24px;
  overflow: hidden;
  background:
    radial-gradient(900px 520px at 10% 8%, rgba(164, 212, 255, 0.5), transparent 62%),
    radial-gradient(820px 520px at 92% 92%, rgba(188, 224, 255, 0.58), transparent 58%),
    linear-gradient(145deg, #eef6ff 0%, #f8fbff 50%, #eaf3ff 100%);
}
.login-page-orb {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
  filter: blur(4px);
}
.orb-one {
  width: 420px;
  height: 420px;
  top: -180px;
  left: -120px;
  background: radial-gradient(circle at 45% 45%, rgba(255, 255, 255, 0.85), rgba(180, 218, 255, 0.4) 58%, transparent 72%);
}
.orb-two {
  width: 380px;
  height: 380px;
  right: -140px;
  bottom: -160px;
  background: radial-gradient(circle at 50% 50%, rgba(255, 255, 255, 0.8), rgba(164, 208, 252, 0.38) 60%, transparent 74%);
}
.login-grid-lines {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image:
    linear-gradient(rgba(120, 168, 220, 0.07) 1px, transparent 1px),
    linear-gradient(90deg, rgba(120, 168, 220, 0.07) 1px, transparent 1px);
  background-size: 46px 46px;
  mask-image: radial-gradient(circle at 50% 46%, #000 0%, transparent 74%);
  -webkit-mask-image: radial-gradient(circle at 50% 46%, #000 0%, transparent 74%);
}

.login-shell {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: minmax(0, 1.06fr) minmax(0, 0.94fr);
  width: min(1120px, 100%);
  min-height: 660px;
  background: #fff;
  border-radius: 32px;
  border: 1px solid rgba(255, 255, 255, 0.75);
  box-shadow: 0 44px 110px rgba(28, 66, 116, 0.2), 0 10px 30px rgba(28, 66, 116, 0.08);
  overflow: hidden;
}

/* ------------------------------ 品牌区 ------------------------------ */
.login-brand {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 40px 44px 28px;
  color: #fff;
  overflow: hidden;
  background: linear-gradient(154deg, #2762ad 0%, #3475c2 46%, #5898de 100%);
}
.brand-orb {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
}
.brand-orb-a {
  width: 430px;
  height: 430px;
  top: -190px;
  right: -160px;
  background: radial-gradient(circle at 40% 45%, rgba(255, 255, 255, 0.3), rgba(255, 255, 255, 0.05) 55%, transparent 70%);
}
.brand-orb-b {
  width: 360px;
  height: 360px;
  bottom: -170px;
  left: -120px;
  background: radial-gradient(circle at 50% 50%, rgba(122, 190, 255, 0.42), transparent 68%);
}
.brand-pattern {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: radial-gradient(rgba(255, 255, 255, 0.2) 1px, transparent 1px);
  background-size: 24px 24px;
  mask-image: linear-gradient(135deg, rgba(0, 0, 0, 0.55), transparent 58%);
  -webkit-mask-image: linear-gradient(135deg, rgba(0, 0, 0, 0.55), transparent 58%);
}
.login-brand-top {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
}
.login-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 14px;
  color: #2a65ad;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 10px 24px rgba(16, 48, 92, 0.24);
}
.login-brand-title {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}
.login-brand-title strong {
  font-size: 17px;
  font-weight: 700;
  letter-spacing: 0.01em;
}
.login-brand-title span {
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: rgba(255, 255, 255, 0.66);
  margin-top: 2px;
}

.login-brand-main {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  flex: 1;
  padding-top: 40px;
}
.login-kicker {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.24);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(6px);
}
.login-brand-main h1 {
  margin: 16px 0 12px;
  font-size: clamp(26px, 2.5vw, 35px);
  font-weight: 700;
  line-height: 1.36;
  letter-spacing: -0.02em;
  color: #fff;
  text-shadow: 0 2px 14px rgba(16, 48, 92, 0.16);
}
.login-slogan {
  max-width: 410px;
  font-size: 13px;
  line-height: 1.85;
  color: rgba(255, 255, 255, 0.82);
}
.login-features {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 11px;
  margin-top: 24px;
}
.login-features li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.feature-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.15);
  border: 1px solid rgba(255, 255, 255, 0.18);
  color: #fff;
}
.login-features li div {
  display: flex;
  flex-direction: column;
  line-height: 1.5;
}
.login-features strong {
  font-size: 12.5px;
  font-weight: 650;
  color: #fff;
}
.login-features span:not(.feature-icon) {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.68);
  margin-top: 1px;
}

.login-preview {
  width: 100%;
  max-width: 420px;
  margin-top: 26px;
  padding: 13px 15px 14px;
  border-radius: 17px;
  background: rgba(255, 255, 255, 0.13);
  border: 1px solid rgba(255, 255, 255, 0.24);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 16px 36px rgba(12, 42, 82, 0.18);
}
.preview-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: rgba(255, 255, 255, 0.72);
  margin-bottom: 9px;
}
.preview-live {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #8dffd0;
  box-shadow: 0 0 0 3px rgba(141, 255, 208, 0.18);
}
.preview-tag {
  margin-left: auto;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.02em;
  color: rgba(255, 255, 255, 0.82);
}
.preview-user {
  width: fit-content;
  max-width: 86%;
  margin-left: auto;
  padding: 7px 11px;
  border-radius: 11px 11px 4px 11px;
  background: rgba(255, 255, 255, 0.94);
  color: #25517f;
  font-size: 11.5px;
  line-height: 1.6;
  box-shadow: 0 5px 14px rgba(12, 42, 82, 0.12);
}
.preview-tool {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin: 9px 0 7px;
  padding: 4px 8px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.2);
  font-size: 10.5px;
  color: rgba(255, 255, 255, 0.9);
}
.preview-tool-icon {
  display: inline-flex;
  color: #cfe8ff;
}
.preview-tool-status {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-left: 3px;
  padding-left: 6px;
  border-left: 1px solid rgba(255, 255, 255, 0.24);
  color: #9dffd6;
  font-weight: 600;
}
.preview-assistant {
  max-width: 92%;
  padding: 7px 11px;
  border-radius: 11px 11px 11px 4px;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: rgba(255, 255, 255, 0.92);
  font-size: 11.5px;
  line-height: 1.65;
}

.login-brand-foot {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 22px;
  font-size: 10.5px;
  color: rgba(255, 255, 255, 0.64);
}
.login-brand-foot > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.brand-foot-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #9dffd6;
}
.brand-version {
  letter-spacing: 0.05em;
}

/* ------------------------------ 表单区 ------------------------------ */
.login-panel {
  display: flex;
  align-items: center;
  padding: 40px 44px;
  background:
    radial-gradient(320px 240px at 100% 0%, rgba(231, 243, 255, 0.85), transparent 70%),
    #fff;
}
.login-panel-inner {
  width: 100%;
  max-width: 392px;
  margin: 0 auto;
}
.login-heading {
  margin-bottom: 22px;
}
.login-eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #3e80cd;
}
.login-heading h2 {
  margin: 7px 0 7px;
  font-size: 25px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-strong);
}
.login-heading p {
  font-size: 12.5px;
  line-height: 1.7;
  color: #738ba5;
}
.login-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.login-form .input {
  padding-top: 11px;
  padding-bottom: 11px;
  font-size: 14px;
  border-radius: 12px;
  background: #f9fcff;
}
.login-form .input:focus {
  background: #fff;
}
.login-form .input-icon-wrap > .input {
  padding-left: 38px;
}
.login-form .input-icon-wrap > .input.has-right-icon {
  padding-right: 42px;
}
.login-form .input-icon {
  left: 13px;
}
.login-error {
  margin-top: 2px;
}
.login-submit {
  margin-top: 4px;
  min-height: 46px;
  font-size: 14.5px;
  letter-spacing: 0.01em;
}
.login-submit .icon {
  margin-left: 2px;
}

.login-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 22px 0 12px;
  font-size: 11px;
  font-weight: 550;
  color: #8ba0b6;
  white-space: nowrap;
}
.login-divider::before,
.login-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--line-soft);
}

.demo-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.demo-account {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 8px 9px;
  border-radius: 13px;
  border: 1px solid var(--line-soft);
  background: #fbfdff;
  text-align: left;
  transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease, transform 0.16s ease;
}
.demo-account:hover {
  border-color: #bcd9f6;
  background: #f4f9ff;
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(58, 110, 170, 0.09);
}
.demo-account.active {
  border-color: #9dc6ef;
  background: #f3f9ff;
  box-shadow: 0 0 0 3px rgba(80, 148, 226, 0.1);
}
.demo-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  border: 1px solid var(--tone-line, var(--blue-line));
}
.demo-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.demo-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  line-height: 1.4;
}
.demo-line strong {
  font-size: 12.5px;
  font-weight: 650;
  color: #2b4865;
}
.demo-role {
  padding: 0 6px;
  border-radius: 999px;
  background: var(--tone-bg, var(--blue-soft));
  color: var(--tone-fg, var(--blue-700));
  font-size: 9.5px;
  font-weight: 600;
  line-height: 1.65;
}
.demo-filled {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 9.5px;
  font-weight: 600;
  color: #1e8a63;
}
.demo-cred {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  font-size: 10.5px;
  color: #7d95ae;
  line-height: 1.5;
}
.demo-cred code {
  padding: 1px 5px;
  border-radius: 5px;
  background: #eef4fb;
  color: #4f6b88;
  font-family: var(--font-mono);
  font-size: 10.5px;
}
.cred-sep {
  color: #b3c2d2;
}
.demo-desc {
  margin-left: 3px;
  color: #98aabf;
  font-size: 10px;
}
.demo-arrow {
  display: inline-flex;
  flex: none;
  color: #9cb1c6;
  transition: transform 0.16s ease, color 0.16s ease;
}
.demo-account:hover .demo-arrow,
.demo-account.active .demo-arrow {
  color: #3b7fd4;
  transform: translateX(2px);
}
.login-foot-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 16px;
  font-size: 10.5px;
  line-height: 1.65;
  color: #92a4b8;
}
.login-foot-note .icon {
  margin-top: 2px;
  flex: none;
}

/* ------------------------------ 响应式 ------------------------------ */
@media (max-width: 1080px) {
  .login-shell {
    grid-template-columns: minmax(0, 1fr);
    max-width: 560px;
    min-height: 0;
  }
  .login-brand {
    padding: 26px 30px 24px;
  }
  .login-brand-main {
    padding-top: 20px;
  }
  .login-brand-main h1 {
    font-size: 24px;
    margin: 10px 0 8px;
  }
  .login-slogan {
    font-size: 12px;
    line-height: 1.75;
  }
  .login-features,
  .login-preview {
    display: none;
  }
  .login-brand-foot {
    margin-top: 18px;
  }
  .login-panel {
    padding: 28px 30px 32px;
    background: #fff;
  }
}

@media (max-width: 600px) {
  .login-page {
    padding: 12px;
    align-items: flex-start;
  }
  .login-shell {
    border-radius: 24px;
    margin: 8px 0;
  }
  .login-brand {
    padding: 22px 20px 18px;
  }
  .login-brand-main {
    padding-top: 14px;
  }
  .login-brand-main h1 {
    font-size: 21px;
  }
  .login-slogan {
    font-size: 11.5px;
  }
  .login-kicker {
    font-size: 10px;
    padding: 4px 9px;
  }
  .login-panel {
    padding: 22px 20px 24px;
  }
  .login-heading h2 {
    font-size: 22px;
  }
  .login-heading {
    margin-bottom: 16px;
  }
  .login-form {
    gap: 12px;
  }
  .demo-desc {
    display: none;
  }
  .login-divider {
    margin-top: 18px;
  }
  .login-brand-foot {
    font-size: 9.5px;
  }
}
</style>
