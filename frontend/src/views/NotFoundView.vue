<script setup lang="ts">
/**
 * 404 页面：登录后访问不存在的站内路径时展示（未登录访问会先被守卫带到登录页）。
 */
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'

const router = useRouter()

function goBack(): void {
  // 有站内历史时返回上一页，否则回到智能体广场
  if (window.history.length > 1) router.back()
  else void router.push('/store')
}
</script>

<template>
  <div class="not-found">
    <div class="nf-card">
      <div class="nf-art" aria-hidden="true">
        <span class="nf-orb nf-orb-a"></span>
        <span class="nf-orb nf-orb-b"></span>
        <span class="nf-code">404</span>
        <span class="nf-compass"><Icon name="search" :size="26" /></span>
        <span class="nf-chip nf-chip-a"><Icon name="sparkles" :size="12" /> 智能体广场</span>
        <span class="nf-chip nf-chip-b"><Icon name="message" :size="12" /> 对话工作台</span>
      </div>
      <span class="nf-eyebrow">PAGE NOT FOUND</span>
      <h2 class="nf-title">页面走丢了</h2>
      <p class="nf-desc">
        你访问的页面不存在，或已被移动、删除。请检查链接是否正确，或从下面的常用入口继续使用工作台。
      </p>
      <div class="nf-actions">
        <RouterLink to="/store" class="btn btn-primary btn-lg">
          <Icon name="sparkles" :size="16" /> 回到智能体广场
        </RouterLink>
        <button type="button" class="btn btn-secondary btn-lg" @click="goBack">
          <Icon name="arrow-left" :size="16" /> 返回上一页
        </button>
      </div>
      <div class="nf-links">
        <span class="nf-links-label">常用入口</span>
        <RouterLink to="/chat" class="nf-link"><Icon name="message" :size="13" /> 对话工作台</RouterLink>
        <RouterLink to="/agents" class="nf-link"><Icon name="bot" :size="13" /> 我的智能体</RouterLink>
        <RouterLink to="/skills" class="nf-link"><Icon name="layers" :size="13" /> 技能组件</RouterLink>
        <RouterLink to="/usage" class="nf-link"><Icon name="chart" :size="13" /> 用量统计</RouterLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.not-found {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: min(620px, calc(100vh - 180px));
  padding: 10px 0 30px;
}
.nf-card {
  width: min(620px, 100%);
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 30px 28px 26px;
  border-radius: 26px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.94), rgba(249, 252, 255, 0.96));
  border: 1px solid var(--line);
  box-shadow: 0 18px 50px rgba(48, 92, 146, 0.1);
  position: relative;
  overflow: hidden;
}
.nf-art {
  position: relative;
  width: 100%;
  height: 160px;
  margin-bottom: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.nf-orb {
  position: absolute;
  border-radius: 50%;
  pointer-events: none;
}
.nf-orb-a {
  width: 220px;
  height: 220px;
  top: -60px;
  left: 50%;
  transform: translateX(-50%);
  background: radial-gradient(circle at 50% 50%, rgba(180, 218, 255, 0.55), rgba(214, 236, 255, 0.28) 55%, transparent 72%);
}
.nf-orb-b {
  width: 150px;
  height: 150px;
  bottom: -50px;
  right: 12%;
  background: radial-gradient(circle at 50% 50%, rgba(202, 231, 255, 0.6), transparent 70%);
}
.nf-code {
  position: relative;
  z-index: 1;
  font-size: clamp(66px, 11vw, 96px);
  font-weight: 800;
  line-height: 1;
  letter-spacing: -0.04em;
  color: transparent;
  background: linear-gradient(150deg, #7db6ee 0%, #3d7fd3 48%, #2a63b1 100%);
  -webkit-background-clip: text;
  background-clip: text;
  filter: drop-shadow(0 8px 20px rgba(61, 127, 211, 0.22));
  user-select: none;
}
.nf-compass {
  position: absolute;
  z-index: 2;
  right: calc(50% - 102px);
  top: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 45px;
  height: 45px;
  border-radius: 14px;
  color: #2f6bb7;
  background: #fff;
  border: 1px solid #cfe4fa;
  box-shadow: 0 10px 24px rgba(48, 92, 146, 0.18);
  transform: rotate(8deg);
}
.nf-chip {
  position: absolute;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 9px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid #d5e7f9;
  box-shadow: 0 8px 18px rgba(48, 92, 146, 0.1);
  font-size: 10px;
  font-weight: 600;
  color: #4d6f92;
  white-space: nowrap;
}
.nf-chip-a {
  left: 2%;
  top: 32px;
  transform: rotate(-5deg);
}
.nf-chip-b {
  left: 8%;
  bottom: 14px;
  transform: rotate(3deg);
}
.nf-eyebrow {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.16em;
  color: #6f9aca;
}
.nf-title {
  margin: 7px 0 8px;
  font-size: clamp(22px, 3vw, 27px);
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-strong);
  line-height: 1.4;
}
.nf-desc {
  max-width: 430px;
  font-size: 13px;
  line-height: 1.75;
  color: #6d849d;
}
.nf-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 20px;
}
.nf-links {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 22px;
  padding-top: 15px;
  border-top: 1px dashed #e4edf7;
  width: 100%;
}
.nf-links-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: #96a8bb;
  margin-right: 3px;
}
.nf-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 8px;
  font-size: 11px;
  font-weight: 550;
  color: #55789c;
  text-decoration: none;
  transition: background 0.15s ease, color 0.15s ease;
}
.nf-link:hover {
  background: #eef6ff;
  color: #255aa4;
  text-decoration: none;
}
@media (max-width: 600px) {
  .nf-card {
    padding: 22px 16px 20px;
    border-radius: 20px;
  }
  .nf-art {
    height: 134px;
  }
  .nf-code {
    font-size: 64px;
  }
  .nf-compass {
    right: calc(50% - 82px);
    top: 14px;
    width: 38px;
    height: 38px;
    border-radius: 12px;
  }
  .nf-chip-a {
    left: 0;
    top: 22px;
  }
  .nf-chip-b {
    left: 2%;
    bottom: 8px;
  }
  .nf-actions {
    width: 100%;
    flex-direction: column;
  }
  .nf-actions .btn {
    width: 100%;
  }
}
</style>
