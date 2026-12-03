<template>
  <section class="sample-handover-panel" data-testid="sample-handover-panel">
    <header class="panel-head">
      <div>
        <h3>样本交接台账</h3>
        <p class="page-desc">
          谱系勾选明细下发标本制作后，交接记录同步到这里；同次交接重复提交只计一笔。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="sample-handover-refresh" :disabled="loading" @click="reload">
          {{ loading ? '刷新中…' : '刷新台账' }}
        </button>
        <RouterLink class="btn primary" data-testid="open-lineage" to="/lineage">打开谱系视图 / 下发交接</RouterLink>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="sample-handover-error">{{ errorMessage }}</p>

    <div class="table-scroll">
      <table class="data-table" data-testid="sample-handover-table">
        <thead>
          <tr>
            <th>交接编号</th>
            <th>状态 / 回包</th>
            <th>来源样本</th>
            <th>标本（当时样本编号）</th>
            <th>经办人</th>
            <th>收件方</th>
            <th>提交时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in handovers" :key="row.id" :data-testid="`sample-handover-row-${row.id}`">
            <td class="mono">{{ row.交接编号 }}</td>
            <td>{{ row.状态 }} / {{ row.回包状态 }}</td>
            <td>{{ sampleText(row) }}</td>
            <td>
              <span v-for="item in row.items" :key="item.specimen_id" class="item-chip">
                {{ item.标本编号 }}<span class="muted">（{{ item.当时样本编号 }}）</span>
              </span>
            </td>
            <td>{{ row.经办人 }}</td>
            <td>{{ row.收件方 }}</td>
            <td>{{ row.提交时间 }}</td>
          </tr>
          <tr v-if="!handovers.length">
            <td colspan="7" class="empty-state">
              暂无标本交接记录；可在谱系视图勾选标本后下发给标本制作。
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchHandovers, type LineageRow } from '@/api/lineage'

const handovers = ref<LineageRow[]>([])
const loading = ref(false)
const errorMessage = ref('')

function sampleText(row: LineageRow): string {
  const snapshots = (row.source_snapshots as Array<Record<string, string>> | undefined) ?? []
  if (snapshots.length) {
    return snapshots.map((s) => `${s.样本编号}｜简称 ${s.简称 || '—'}｜原采集号 ${s.原采集号 || '—'}`).join('；')
  }
  return String(row.sample_id ?? '—')
}

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    const result = await fetchHandovers()
    handovers.value = result.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交接台账读取失败'
  } finally {
    loading.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.sample-handover-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin: 18px 0;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.panel-head h3 {
  margin: 0;
  font-size: 18px;
}
.mono {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
}
.muted {
  color: var(--muted);
}
.item-chip {
  display: inline-block;
  margin: 2px 6px 2px 0;
  font-size: 12px;
  white-space: nowrap;
}
</style>
