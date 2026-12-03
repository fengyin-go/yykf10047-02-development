<template>
  <section class="page lineage-page" data-testid="lineage-view">
    <header class="page-head">
      <div>
        <h2>样本谱系与标本领用</h2>
        <p class="page-desc">
          样本与标本双向清单：同名简称（如两份 S19）按样本编号、原采集号分开列示；
          勾选谱系明细下发标本制作，交接结果同步样本台账，经办人签收原件或补报，全程可回查当时来源。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="lineage-register-sample" type="button" @click="openSampleModal">
          登记样本（同名来源）
        </button>
        <button class="btn" data-testid="lineage-register-specimen" type="button" @click="openSpecimenModal">
          为样本登记标本
        </button>
        <RouterLink class="btn" data-testid="lineage-back-sample" to="/sample">返回样本登记页</RouterLink>
      </div>
    </header>

    <form class="filter-bar lineage-filter" @submit.prevent="reload">
      <label class="filter-item">
        <span>简称</span>
        <input v-model="filters.简称" data-testid="filter-简称" placeholder="如 S19" />
      </label>
      <label class="filter-item">
        <span>原采集号</span>
        <input v-model="filters.原采集号" data-testid="filter-原采集号" placeholder="按原采集号筛标本" />
      </label>
      <label class="filter-item">
        <span>样本编号</span>
        <input v-model="filters.样本编号" data-testid="filter-样本编号" placeholder="按样本编号" />
      </label>
      <label class="filter-item">
        <span>关键词</span>
        <input v-model="filters.keyword" data-testid="lineage-filter-keyword" placeholder="标本号/来源/收件人" />
      </label>
      <button class="btn primary" data-testid="query" type="submit" :disabled="loading">查询谱系</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <p v-if="pageError" class="error-text banner" role="alert" data-testid="lineage-error">{{ pageError }}</p>
    <p v-if="notice" class="notice success banner" role="status" data-testid="lineage-notice">{{ notice }}</p>

    <div v-if="lineage.same_name_sources.length" class="notice warn" data-testid="same-name-notice">
      <strong>同名简称来源已分开列示：</strong>
      <span v-for="item in lineage.same_name_sources" :key="item.简称" class="same-name-item">
        简称「{{ item.简称 }}」对应 {{ item.count }} 份样本：
        <b v-for="(no, idx) in item.sample_nos" :key="no">{{ no }}{{ idx < item.sample_nos.length - 1 ? '、' : '' }}</b>
        （按样本编号与原采集号区分，不会合并）
      </span>
    </div>

    <div class="dispatch-bar" data-testid="selection-bar">
      <span>
        已勾选 <strong class="selected-count" data-testid="selected-count">{{ selectedIds.length }}</strong> 份标本
        <span class="muted">（勾选快照在提交时按标本 ID 精确校验，移位/改号会触发冲突拦截）</span>
      </span>
      <div class="dispatch-bar-actions">
        <button class="btn ghost" type="button" :disabled="!selectedIds.length" @click="clearSelection">清空勾选</button>
        <button class="btn primary" data-testid="dispatch-selected" type="button" :disabled="!selectedIds.length" @click="openDispatch">
          下发给标本制作（交接）
        </button>
      </div>
    </div>

    <div v-if="loading" class="loading-line" data-testid="lineage-loading">谱系加载中…</div>

    <!-- ================= 样本 -> 标本 分组清单 ================= -->
    <article
      v-for="group in lineage.groups"
      :key="group.id"
      class="lineage-group"
      :data-testid="`lineage-sample-${group.id}`"
      :data-sample-no="group.样本编号"
      :data-short-name="group.简称"
    >
      <header class="group-head">
        <div class="group-identity">
          <h3 class="group-title">
            样本 {{ group.样本编号 }}
            <span class="badge short-badge" :class="{ warn: group.same_short_name }" data-testid="short-name-badge">
              简称 {{ group.简称 || '—' }}
              <template v-if="group.same_short_name"> · 同名 {{ group.same_name_count }} 份，已分开</template>
            </span>
            <span class="badge">原采集号：{{ group.原采集号 || '—' }}</span>
            <span class="badge">来源号：{{ group.来源号 || '—' }}</span>
            <span class="badge">领件号：{{ group.领件号 || '—' }}</span>
            <span class="badge">箱号：{{ group.箱号 || '—' }}</span>
            <span class="badge">经办人：{{ group.经办人 || group.负责人 || '—' }}</span>
            <span class="badge">来源：{{ group.来源 || '—' }}</span>
            <span v-if="group.签收状态" class="badge receipt-badge">{{ group.签收状态 }}</span>
          </h3>
        </div>
        <div class="group-actions">
          <button class="link" :data-testid="`correct-source-${group.id}`" type="button" @click="openSourceModal(group)">改正来源号</button>
          <button class="link" :data-testid="`correct-box-${group.id}`" type="button" @click="openBoxModal(group)">更正箱号</button>
          <button class="link" :data-testid="`receipt-${group.id}`" type="button" @click="openReceipt(group, '签收原件')">签收原件</button>
          <button class="link" :data-testid="`supplement-${group.id}`" type="button" @click="openReceipt(group, '补报')">补报</button>
          <button class="link" :data-testid="`toggle-ledger-${group.id}`" type="button" @click="toggleLedger(group)">
            {{ ledgerOpenId === group.id ? '收起台账' : '样本台账' }}
          </button>
        </div>
      </header>

      <div v-if="group.改号记录 && group.改号记录.length" class="history-box" :data-testid="`source-history-${group.id}`">
        <h4>来源号改号留痕（旧领件号与换号原因仍可回查）</h4>
        <div v-for="h in group.改号记录" :key="h.id" class="history-item" :data-testid="`renumber-history-${h.id}`">
          <span class="history-tag">改号</span>
          旧领件号 <strong class="old-no" data-testid="old-requisition-no">{{ h.旧领件号 }}</strong>
          → 新来源号 <strong>{{ h.新来源号 }}</strong>；
          换号原因：<span data-testid="renumber-reason-text">{{ h.换号原因 }}</span>；
          {{ h.操作人 }} · {{ h.时间 }}
        </div>
      </div>

      <div v-if="group.箱号变更记录 && group.箱号变更记录.length" class="history-box box-history" :data-testid="`box-history-${group.id}`">
        <h4>箱号更正记录</h4>
        <div v-for="h in group.箱号变更记录" :key="h.id" class="history-item">
          <span class="history-tag box">箱号</span>
          {{ h.旧箱号 || '—' }} → <strong>{{ h.新箱号 }}</strong>
          <template v-if="h.更正原因">；原因：{{ h.更正原因 }}</template>；{{ h.操作人 }} · {{ h.时间 }}
        </div>
      </div>

      <div class="table-scroll specimen-scroll">
        <table class="data-table specimen-table">
          <thead>
            <tr>
              <th class="col-check">勾选</th>
              <th>标本编号（现）</th>
              <th>当时使用样本编号</th>
              <th>简称</th>
              <th>原采集号</th>
              <th>制作方法</th>
              <th>保存位置 / 当前收件人</th>
              <th>交接状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="sp in group.specimens"
              :key="sp.id"
              :data-testid="`lineage-specimen-${sp.id}`"
              :data-specimen-no="sp.标本编号"
              :data-revision="sp.revision"
              :data-recipient="sp['当前收件人'] || ''"
            >
              <td class="col-check">
                <input
                  type="checkbox"
                  class="spec-check"
                  :data-testid="`select-specimen-${sp.id}`"
                  :checked="selectedIds.includes(sp.id)"
                  :disabled="!canSelect(sp)"
                  @change="toggleSelect(sp, $event)"
                />
              </td>
              <td>
                <span data-testid="specimen-current-no">{{ sp.标本编号 }}</span>
                <span v-if="sp.改号记录 && sp.改号记录.length" class="renamed-tag" data-testid="specimen-renamed-tag">已改号</span>
              </td>
              <td class="at-time-no" data-testid="at-time-sample-no">{{ sp.当时样本编号 || sp.来源样本 || '—' }}</td>
              <td>{{ sp.简称 || group.简称 || '—' }}</td>
              <td>{{ sp.原采集号 || group.原采集号 || '—' }}</td>
              <td>{{ sp.制作方法 || '—' }}</td>
              <td>
                <div>{{ sp.保存位置 || '—' }}</div>
                <div class="muted">收件人：{{ sp['当前收件人'] || sp.归属人 || '—' }}</div>
              </td>
              <td>
                <span class="status-pill" :data-status="sp.交接状态" :data-testid="`specimen-status-${sp.id}`">
                  {{ sp.交接状态 || '未交接' }}
                </span>
                <div v-if="sp['当前交接单号']" class="muted small">{{ sp['当前交接单号'] }}</div>
              </td>
              <td class="row-actions">
                <button class="link" :data-testid="`relocate-specimen-${sp.id}`" type="button" @click="openRelocate(sp, group)">移位</button>
                <button class="link" :data-testid="`renumber-specimen-${sp.id}`" type="button" @click="openSpecimenRenumber(sp)">标本改号</button>
                <button class="link" :data-testid="`trace-specimen-${sp.id}`" type="button" @click="openTrace(sp)">去向追溯</button>
              </td>
            </tr>
            <tr v-if="!group.specimens.length">
              <td colspan="9" class="empty-state">
                该来源样本暂无标本。同名简称的另一份样本若已登记标本，会在其独立分组下展示，不会串用。
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="ledgerOpenId === group.id && ledgerMap[group.id]" class="ledger-box" :data-testid="`ledger-${group.id}`">
        <h4>样本台账 · {{ group.样本编号 }}</h4>
        <div class="ledger-grid">
          <div>
            <h5>交接记录（{{ ledgerMap[group.id].handovers.length }}）</h5>
            <table class="data-table compact">
              <thead><tr><th>交接编号</th><th>状态</th><th>标本</th><th>经办人</th><th>时间</th></tr></thead>
              <tbody>
                <tr v-for="h in ledgerMap[group.id].handovers" :key="h.id">
                  <td>{{ h.交接编号 }}</td>
                  <td>{{ h.状态 }} / {{ h.回包状态 }}</td>
                  <td>{{ (h.items || []).map((i: any) => i.标本编号).join('、') }}</td>
                  <td>{{ h.经办人 }}</td>
                  <td>{{ h.提交时间 }}</td>
                </tr>
                <tr v-if="!ledgerMap[group.id].handovers.length"><td colspan="5" class="empty-state">暂无交接</td></tr>
              </tbody>
            </table>
          </div>
          <div>
            <h5>台账事件（{{ ledgerMap[group.id].events.length }}）</h5>
            <ul class="event-list">
              <li v-for="e in ledgerMap[group.id].events" :key="e.id" :data-testid="`ledger-event-${e.id}`">
                <span class="event-time">{{ e.时间 }}</span>
                <span class="event-action">{{ e.动作 }}</span>
                <span class="event-summary">{{ eventSummary(e) }}</span>
              </li>
              <li v-if="!ledgerMap[group.id].events.length" class="empty-state">暂无台账事件</li>
            </ul>
          </div>
        </div>
      </div>
    </article>

    <p v-if="!lineage.groups.length && !loading" class="empty-state big" data-testid="lineage-empty">
      没有符合条件的样本谱系，可先登记两份简称相同的样本并为其中一份登记标本。
    </p>

    <!-- ================= 标本 -> 样本 双向清单 ================= -->
    <section class="reverse-section" data-testid="reverse-list">
      <h3>标本 → 来源样本双向清单</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>标本编号</th>
              <th>当时使用的样本编号</th>
              <th>来源样本（现档案）</th>
              <th>简称</th>
              <th>原采集号</th>
              <th>来源号/旧领件号</th>
              <th>当前位置 / 收件人</th>
              <th>交接状态</th>
              <th>追溯</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="sp in lineage.specimens" :key="`rev-${sp.id}`" :data-testid="`reverse-row-${sp.id}`">
              <td>{{ sp.标本编号 }}</td>
              <td class="at-time-no">{{ sp.当时样本编号 || '—' }}</td>
              <td>{{ sp.source_sample_no || sp.来源样本 || '未关联' }}</td>
              <td>{{ sp.简称 || sp.source_short_name || '—' }}</td>
              <td>{{ sp.原采集号 || sp.source_collection_no || '—' }}</td>
              <td>{{ sp.当时来源号 || '—' }}</td>
              <td>{{ sp.保存位置 || '—' }} / {{ sp['当前收件人'] || '—' }}</td>
              <td>{{ sp.交接状态 || '未交接' }}</td>
              <td><button class="link" type="button" @click="openTrace(sp)">去向与来源追溯</button></td>
            </tr>
            <tr v-if="!lineage.specimens.length">
              <td colspan="9" class="empty-state">当前筛选下没有标本记录</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ================= 交接记录 ================= -->
    <section class="handover-panel" data-testid="handover-panel">
      <h3>交接记录（下发标本制作，结果同步样本台账）</h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="handover-list">
          <thead>
            <tr>
              <th>交接编号</th>
              <th>幂等键</th>
              <th>状态 / 回包</th>
              <th>样本</th>
              <th>标本（当时样本编号）</th>
              <th>经办人</th>
              <th>收件方</th>
              <th>提交时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="h in handovers" :key="h.id" :data-testid="`handover-row-${h.id}`" :data-key="h.idempotency_key">
              <td>{{ h.交接编号 }}</td>
              <td class="mono small">{{ h.idempotency_key }}</td>
              <td>
                <span class="status-pill" :data-status="h.状态">{{ h.状态 }}</span>
                <span class="muted small">/ {{ h.回包状态 }}</span>
              </td>
              <td>{{ (h.source_snapshots || []).map((s: any) => `${s.样本编号}(${s.简称})`).join('、') || h.sample_id }}</td>
              <td>
                <span v-for="it in h.items" :key="it.specimen_id" class="item-chip">
                  {{ it.标本编号 }}<span class="muted">（{{ it.当时样本编号 }}）</span>
                </span>
              </td>
              <td>{{ h.经办人 }}</td>
              <td>{{ h.收件方 }}</td>
              <td>{{ h.提交时间 }}</td>
              <td class="row-actions">
                <button
                  v-if="h.回包状态 !== '已回包'"
                  class="link"
                  :data-testid="`ack-handover-${h.id}`"
                  type="button"
                  @click="acknowledge(h)"
                >登记制作回包</button>
                <span v-else class="muted">已回包 {{ h.回包时间 }}</span>
              </td>
            </tr>
            <tr v-if="!handovers.length">
              <td colspan="9" class="empty-state">暂无交接记录；在上方勾选谱系标本后下发即生成</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ================= 登记样本弹窗 ================= -->
    <div v-if="modal === 'sample'" class="modal-backdrop" data-testid="sample-modal">
      <form class="modal wide-modal" @submit.prevent="submitSample">
        <h3>登记样本（两份简称可相同，靠编号/原采集号区分）</h3>
        <div class="form-grid">
          <label class="create-field"><span>样本编号 *</span><input v-model="form['样本编号']" data-testid="lineage-create-sample-no" required /></label>
          <label class="create-field"><span>简称 *（同名时请配合原采集号区分）</span><input v-model="form['简称']" data-testid="lineage-create-short" placeholder="S19" required /></label>
          <label class="create-field"><span>原采集号 *（谱系筛选主键）</span><input v-model="form['原采集号']" data-testid="lineage-create-collection" required /></label>
          <label class="create-field"><span>样本类型 *</span><input v-model="form['样本类型']" data-testid="lineage-create-type" required /></label>
          <label class="create-field"><span>采集日期 *</span><input v-model="form['采集日期']" data-testid="lineage-create-date" type="date" required /></label>
          <label class="create-field"><span>箱号（同箱可相同）</span><input v-model="form['箱号']" data-testid="lineage-create-box" /></label>
          <label class="create-field"><span>来源号（可后续更正并留痕）</span><input v-model="form['来源号']" data-testid="lineage-create-source-no" /></label>
          <label class="create-field"><span>领件号</span><input v-model="form['领件号']" data-testid="lineage-create-requisition-no" /></label>
          <label class="create-field"><span>经办人</span><input v-model="form['经办人']" data-testid="lineage-create-operator" /></label>
          <label class="create-field"><span>来源（采血/送检单位）</span><input v-model="form['来源']" data-testid="lineage-create-source" /></label>
          <label class="create-field"><span>保存条件</span><input v-model="form['保存条件']" /></label>
          <label class="create-field"><span>负责人</span><input v-model="form['负责人']" /></label>
          <label class="create-field full"><span>附注</span><input v-model="form['附注']" /></label>
        </div>
        <p v-if="modalError" class="error-text" data-testid="sample-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-lineage-sample" type="submit" :disabled="submitting">{{ submitting ? '提交中…' : '确认登记样本' }}</button>
        </div>
      </form>
    </div>

    <!-- ================= 登记标本弹窗（可一次两条） ================= -->
    <div v-if="modal === 'specimen'" class="modal-backdrop" data-testid="specimen-modal">
      <form class="modal wide-modal" @submit.prevent="submitSpecimens">
        <h3>为来源样本登记标本（可一次登记两条）</h3>
        <label class="create-field">
          <span>来源样本 *（同名简称时务必选准样本编号）</span>
          <select v-model="form.sample_id" data-testid="specimen-source-select" required>
            <option value="" disabled>请选择样本</option>
            <option v-for="g in allGroups" :key="g.id" :value="g.id">
              {{ g.样本编号 }}｜简称 {{ g.简称 || '—' }}｜原采集号 {{ g.原采集号 || '—' }}｜箱 {{ g.箱号 || '—' }}
            </option>
          </select>
        </label>
        <div v-for="(row, idx) in specRows" :key="idx" class="spec-row">
          <h4>标本 {{ idx + 1 }}</h4>
          <div class="form-grid">
            <label class="create-field"><span>标本编号 *</span><input v-model="row.标本编号" :data-testid="`specimen-row-no-${idx}`" required /></label>
            <label class="create-field"><span>制作方法 *</span><input v-model="row.制作方法" :data-testid="`specimen-row-method-${idx}`" required /></label>
            <label class="create-field"><span>保存位置</span><input v-model="row.保存位置" :data-testid="`specimen-row-location-${idx}`" /></label>
            <label class="create-field"><span>负责人</span><input v-model="row.负责人" :data-testid="`specimen-row-owner-${idx}`" /></label>
          </div>
          <button class="btn ghost small-btn" type="button" @click="removeSpecRow(idx)" :disabled="specRows.length === 1">移除该条</button>
        </div>
        <button class="btn" type="button" data-testid="add-spec-row" @click="addSpecRow">＋ 再加一条标本</button>
        <p v-if="modalError" class="error-text" data-testid="specimen-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-lineage-specimens" type="submit" :disabled="submitting">{{ submitting ? '提交中…' : '确认登记标本' }}</button>
        </div>
      </form>
    </div>

    <!-- ================= 改正来源号 ================= -->
    <div v-if="modal === 'source'" class="modal-backdrop" data-testid="source-modal">
      <form class="modal" @submit.prevent="submitSource">
        <h3>改正来源号 · 样本 {{ activeGroup?.样本编号 }}</h3>
        <p class="muted">当前来源号 / 旧领件号：<strong data-testid="source-current-old">{{ activeGroup?.来源号 || activeGroup?.领件号 }}</strong>。改号后旧领件号与原因永久留痕。</p>
        <label class="create-field"><span>新来源号 *</span><input v-model="form['新来源号']" data-testid="new-source-no" required /></label>
        <label class="create-field"><span>换号原因 *</span><input v-model="form['换号原因']" data-testid="renumber-reason" placeholder="例如：来源单位换号，原领件号作废" required /></label>
        <label class="create-field"><span>操作人</span><input v-model="form['操作人']" data-testid="renumber-operator" /></label>
        <p v-if="modalError" class="error-text" data-testid="source-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-correct-source" type="submit" :disabled="submitting">{{ submitting ? '提交中…' : '确认改号并留痕' }}</button>
        </div>
      </form>
    </div>

    <!-- ================= 更正箱号 ================= -->
    <div v-if="modal === 'box'" class="modal-backdrop" data-testid="box-modal">
      <form class="modal" @submit.prevent="submitBox">
        <h3>更正箱号 · 样本 {{ activeGroup?.样本编号 }}</h3>
        <p class="muted">当前箱号：<strong>{{ activeGroup?.箱号 || '—' }}</strong></p>
        <label class="create-field"><span>新箱号 *</span><input v-model="form['新箱号']" data-testid="new-box-no" required /></label>
        <label class="create-field"><span>更正原因</span><input v-model="form['更正原因']" data-testid="box-reason" /></label>
        <label class="create-field"><span>操作人</span><input v-model="form['操作人']" data-testid="box-operator" /></label>
        <p v-if="modalError" class="error-text">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-correct-box" type="submit" :disabled="submitting">确认更正</button>
        </div>
      </form>
    </div>

    <!-- ================= 标本移位 ================= -->
    <div v-if="modal === 'relocate'" class="modal-backdrop" data-testid="relocate-modal">
      <form class="modal" @submit.prevent="submitRelocate">
        <h3>标本移位 · {{ activeSpecimen?.标本编号 }}</h3>
        <p class="muted">
          当前位置：{{ activeSpecimen?.保存位置 || '—' }}；当前收件人：{{ activeSpecimen?.['当前收件人'] || '—' }}。
          移位由另一人办理后，旧勾选清单不会把该标本自动交给新收件人。
        </p>
        <label class="create-field"><span>新位置</span><input v-model="form['新位置']" data-testid="relocate-location" /></label>
        <label class="create-field"><span>新收件人（归属）</span><input v-model="form['新收件人']" data-testid="relocate-recipient" placeholder="如 赵收件" /></label>
        <label class="create-field"><span>移位操作人（建议与勾选经办人不同）</span><input v-model="form['操作人']" data-testid="relocate-operator" /></label>
        <label class="create-field"><span>移位原因</span><input v-model="form['移位原因']" data-testid="relocate-reason" /></label>
        <p v-if="modalError" class="error-text" data-testid="relocate-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-relocate" type="submit" :disabled="submitting">{{ submitting ? '提交中…' : '确认移位' }}</button>
        </div>
      </form>
    </div>

    <!-- ================= 标本改号 ================= -->
    <div v-if="modal === 'renumber'" class="modal-backdrop" data-testid="specimen-renumber-modal">
      <form class="modal" @submit.prevent="submitSpecimenRenumber">
        <h3>标本改号 · 现编号 {{ activeSpecimen?.标本编号 }}</h3>
        <label class="create-field"><span>新标本编号 *</span><input v-model="form['新标本编号']" data-testid="new-specimen-no" required /></label>
        <label class="create-field"><span>改号原因 *</span><input v-model="form['改号原因']" data-testid="specimen-renumber-reason" required /></label>
        <label class="create-field"><span>操作人</span><input v-model="form['操作人']" data-testid="specimen-renumber-operator" /></label>
        <p class="muted">改号后的去向（位置/收件人/交接单）可在“去向追溯”中列出。</p>
        <p v-if="modalError" class="error-text">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" data-testid="submit-specimen-renumber" type="submit" :disabled="submitting">确认改号</button>
        </div>
      </form>
    </div>

    <!-- ================= 签收 / 补报 ================= -->
    <div v-if="modal === 'receipt'" class="modal-backdrop" data-testid="receipt-modal">
      <form class="modal" @submit.prevent="submitReceipt">
        <h3>{{ form['type'] }} · 样本 {{ activeGroup?.样本编号 }}</h3>
        <p class="muted">经办人将据此签收原件或提交补报；当时来源（编号/采集号/来源号/箱号）随记录快照留存。</p>
        <label class="create-field"><span>经办人</span><input v-model="form['经办人']" data-testid="receipt-operator" /></label>
        <label v-if="form['type'] === '补报'" class="create-field">
          <span>补报内容 *</span><input v-model="form['补报内容']" data-testid="supplement-content" required />
        </label>
        <label class="create-field"><span>备注</span><input v-model="form['备注']" data-testid="receipt-remark" /></label>
        <p v-if="modalError" class="error-text" data-testid="receipt-modal-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeModal">取消</button>
          <button class="btn primary" :data-testid="form['type'] === '签收原件' ? 'submit-receipt' : 'submit-supplement'" type="submit" :disabled="submitting">
            确认{{ form['type'] }}
          </button>
        </div>
      </form>
    </div>

    <!-- ================= 下发交接确认 ================= -->
    <div v-if="modal === 'dispatch'" class="modal-backdrop" data-testid="dispatch-modal">
      <form class="modal wide-modal" @submit.prevent="submitDispatch()">
        <h3>确认下发标本领用（交接）</h3>
        <p class="muted">
          本次交接键 <code class="mono" data-testid="dispatch-key">{{ dispatchKey }}</code>；
          回包断开后重新提交将复用同一键，服务端只写入一笔交接记录。
        </p>
        <div class="table-scroll">
          <table class="data-table compact" data-testid="dispatch-pinned">
            <thead><tr><th>标本编号</th><th>当时样本编号</th><th>原采集号</th><th>勾选时版本</th><th>勾选时位置/收件人</th></tr></thead>
            <tbody>
              <tr v-for="sp in pinned" :key="sp.id" :data-testid="`dispatch-item-${sp.id}`">
                <td>{{ sp.标本编号 }}</td>
                <td>{{ sp.当时样本编号 }}</td>
                <td>{{ sp.原采集号 }}</td>
                <td>{{ sp.revision }}</td>
                <td>{{ sp.保存位置 || '—' }} / {{ sp['当前收件人'] || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="form-grid">
          <label class="create-field"><span>交出经办人</span><input v-model="dispatchForm.经办人" data-testid="dispatch-operator" :placeholder="defaultOperator" /></label>
          <label class="create-field"><span>收件方（标本制作）</span><input v-model="dispatchForm.收件方" data-testid="dispatch-recipient" /></label>
          <label class="create-field full"><span>备注</span><input v-model="dispatchForm.备注" data-testid="dispatch-remark" /></label>
        </div>
        <p v-if="dispatchError" class="error-text banner" role="alert" data-testid="dispatch-error">
          {{ dispatchError }}
          <span v-if="dispatchConflicts.length" class="conflict-list">
            <span v-for="(c, i) in dispatchConflicts" :key="i" class="conflict-item">· {{ c.message }}</span>
          </span>
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeDispatch">取消</button>
          <button v-if="dispatchNetworkError" class="btn" data-testid="dispatch-retry" type="button" :disabled="dispatchBusy" @click="submitDispatch(true)">
            {{ dispatchBusy ? '提交中…' : '重新提交（同一交接键）' }}
          </button>
          <button v-if="dispatchConflict" class="btn ghost" data-testid="dispatch-refresh" type="button" @click="refreshAfterConflict">
            刷新最新清单并重新勾选
          </button>
          <button class="btn primary" data-testid="confirm-handover" type="submit" :disabled="dispatchBusy">
            {{ dispatchBusy ? '提交中…' : '确认提交交接' }}
          </button>
        </div>
      </form>
    </div>

    <!-- ================= 去向追溯 ================= -->
    <div v-if="modal === 'trace'" class="modal-backdrop" data-testid="trace-modal">
      <div class="modal wide-modal">
        <h3>标本去向与来源追溯</h3>
        <div v-if="traceLoading" class="loading-line">追溯加载中…</div>
        <template v-else-if="traceData">
          <dl class="trace-grid">
            <dt>标本编号（现）</dt><dd data-testid="trace-specimen-no">{{ traceData.specimen.标本编号 }}</dd>
            <dt>当时使用样本编号</dt><dd data-testid="trace-at-sample-no">{{ traceData.specimen.当时样本编号 }}</dd>
            <dt>来源样本</dt><dd>{{ traceData.source_sample ? `${traceData.source_sample.样本编号}（简称 ${traceData.source_sample.简称 || '—'}，原采集号 ${traceData.source_sample.原采集号 || '—'}）` : '未关联' }}</dd>
            <dt>当前位置</dt><dd>{{ traceData.current_destination.保存位置 || '—' }}</dd>
            <dt>当前收件人</dt><dd data-testid="trace-recipient">{{ traceData.current_destination.当前收件人 || '—' }}</dd>
            <dt>交接状态</dt><dd>{{ traceData.current_destination.交接状态 }} {{ traceData.current_destination.当前交接单号 ? `（${traceData.current_destination.当前交接单号}）` : '' }}</dd>
          </dl>
          <h4>改号记录（{{ traceData.renumber_history.length }}）</h4>
          <ul class="event-list">
            <li v-for="h in traceData.renumber_history" :key="h.id">{{ h.时间 }}：{{ h.旧标本编号 }} → {{ h.新标本编号 }}；原因：{{ h.改号原因 || '—' }}</li>
            <li v-if="!traceData.renumber_history.length" class="empty-state">无改号记录</li>
          </ul>
          <h4>移位记录（{{ traceData.relocate_history.length }}）</h4>
          <ul class="event-list">
            <li v-for="h in traceData.relocate_history" :key="h.id">
              {{ h.时间 }}：{{ h.旧位置 || '—' }} / {{ h.旧收件人 || '—' }} → {{ h.新位置 || '—' }} / {{ h.新收件人 || '—' }}（{{ h.操作人 }}）
            </li>
            <li v-if="!traceData.relocate_history.length" class="empty-state">无移位记录</li>
          </ul>
          <h4>交接去向（{{ traceData.handovers.length }}）</h4>
          <ul class="event-list">
            <li v-for="h in traceData.handovers" :key="h.id">
              {{ h.提交时间 }}：{{ h.交接编号 }} → {{ h.收件方 }}（{{ h.状态 }}/{{ h.回包状态 }}），经办人 {{ h.经办人 }}
            </li>
            <li v-if="!traceData.handovers.length" class="empty-state">尚未交接</li>
          </ul>
        </template>
        <p v-else class="error-text">追溯数据读取失败</p>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="closeModal">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { createEntry } from '@/api/backend-service'
import {
  acknowledgeHandover,
  correctSampleBox,
  correctSampleSource,
  createHandover,
  createLinkedSpecimens,
  fetchHandovers,
  fetchLineage,
  fetchSampleLedger,
  fetchSpecimenTrace,
  recordSampleReceipt,
  relocateSpecimen,
  renumberSpecimen,
  type LedgerResult,
  type LineageGroup,
  type LineageResult,
  type LineageRow,
  type TraceResult,
} from '@/api/lineage'

type ModalKind = '' | 'sample' | 'specimen' | 'source' | 'box' | 'relocate' | 'renumber' | 'receipt' | 'dispatch' | 'trace'

const emptyLineage = (): LineageResult => ({
  ok: false, groups: [], samples: [], specimens: [], orphan_specimens: [],
  same_name_sources: [], total_samples: 0, total_specimens: 0,
})

const loading = ref(false)
const pageError = ref('')
const notice = ref('')
const lineage = ref<LineageResult>(emptyLineage())
const allGroups = ref<LineageGroup[]>([])
const handovers = ref<LineageRow[]>([])
const filters = reactive<Record<string, string>>({ 简称: '', 原采集号: '', 样本编号: '', keyword: '' })

const selectedIds = ref<number[]>([])
const modal = ref<ModalKind>('')
const submitting = ref(false)
const modalError = ref('')
const form = reactive<Record<string, any>>({})
const activeGroup = ref<LineageGroup | null>(null)
const activeSpecimen = ref<LineageRow | null>(null)

const specRows = ref<Array<Record<string, string>>>([
  { 标本编号: '', 制作方法: '', 保存位置: '', 负责人: '' },
])

const ledgerOpenId = ref<number | null>(null)
const ledgerMap = ref<Record<number, LedgerResult>>({})

const traceData = ref<TraceResult | null>(null)
const traceLoading = ref(false)

const dispatchForm = reactive({ 经办人: '', 收件方: '标本制作室', 备注: '' })
const dispatchKey = ref('')
const pinned = ref<LineageRow[]>([])
const dispatchError = ref('')
const dispatchBusy = ref(false)
const dispatchNetworkError = ref(false)
const dispatchConflict = ref(false)
const dispatchConflicts = ref<Array<Record<string, any>>>([])

const selectedSpecimens = computed<LineageRow[]>(() => {
  const all = lineage.value.groups.flatMap((g) => g.specimens)
  return selectedIds.value
    .map((id) => all.find((sp) => sp.id === id))
    .filter((sp): sp is LineageRow => Boolean(sp))
})

const defaultOperator = computed(() => {
  const first = pinned.value[0]
  if (!first) return '样本经办人'
  const group = lineage.value.groups.find((g) => g.specimens.some((sp) => sp.id === first.id))
  return String(group?.经办人 || group?.负责人 || '样本经办人')
})

function errMsg(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请稍后重试'
}

function flash(message: string) {
  notice.value = message
}

function canSelect(sp: LineageRow): boolean {
  return !sp['当前交接单号'] && sp.交接状态 !== '已下发' && sp.交接状态 !== '已交接'
}

function toggleSelect(sp: LineageRow, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  if (checked) {
    if (!selectedIds.value.includes(sp.id)) selectedIds.value.push(sp.id)
  } else {
    selectedIds.value = selectedIds.value.filter((id) => id !== sp.id)
  }
}

function clearSelection() {
  selectedIds.value = []
}

function resetFilters() {
  filters.简称 = ''
  filters.原采集号 = ''
  filters.样本编号 = ''
  filters.keyword = ''
  void reload()
}

let requestSeq = 0
async function reload() {
  const seq = ++requestSeq
  loading.value = true
  pageError.value = ''
  try {
    const params: Record<string, string> = {}
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) params[key] = value.trim()
    }
    const [lin, hos, all] = await Promise.all([
      fetchLineage(params),
      fetchHandovers(),
      fetchLineage({}),
    ])
    if (seq !== requestSeq) return
    lineage.value = lin
    handovers.value = hos.items
    allGroups.value = all.groups
    const visibleIds = new Set(lin.groups.flatMap((g) => g.specimens.map((sp) => sp.id)))
    selectedIds.value = selectedIds.value.filter((id) => visibleIds.has(id))
  } catch (error) {
    if (seq === requestSeq) pageError.value = errMsg(error)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function openModal(kind: ModalKind, init: Record<string, any> = {}) {
  modalError.value = ''
  Object.keys(form).forEach((key) => delete form[key])
  Object.assign(form, init)
  modal.value = kind
}

function closeModal() {
  if (submitting.value || dispatchBusy.value) return
  modal.value = ''
  modalError.value = ''
}

// ------------------------------------------------------------- 登记样本
function openSampleModal() {
  const today = new Date().toISOString().slice(0, 10)
  openModal('sample', {
    样本编号: '', 简称: 'S19', 原采集号: '', 样本类型: '全血样本', 采集日期: today,
    箱号: '', 来源号: '', 领件号: '', 经办人: '', 来源: '', 保存条件: '', 负责人: '', 附注: '',
  })
}

async function submitSample() {
  modalError.value = ''
  if (!form['样本编号'] || !form['样本类型'] || !form['采集日期']) {
    modalError.value = '请填写样本编号、样本类型、采集日期'
    return
  }
  submitting.value = true
  try {
    const result = await createEntry('sample', { ...form })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(`样本 ${form['样本编号']} 已登记，可在谱系中为其登记标本`)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

// ------------------------------------------------------------- 登记标本
function openSpecimenModal() {
  specRows.value = [{ 标本编号: '', 制作方法: '', 保存位置: '', 负责人: '' }]
  openModal('specimen', { sample_id: allGroups.value.length === 1 ? allGroups.value[0].id : '' })
}

function addSpecRow() {
  specRows.value.push({ 标本编号: '', 制作方法: '', 保存位置: '', 负责人: '' })
}

function removeSpecRow(index: number) {
  if (specRows.value.length > 1) specRows.value.splice(index, 1)
}

async function submitSpecimens() {
  modalError.value = ''
  if (!form.sample_id) {
    modalError.value = '请选择来源样本（同名简称时按样本编号区分）'
    return
  }
  const items = specRows.value
    .map((row) => ({
      标本编号: row.标本编号.trim(),
      制作方法: row.制作方法.trim(),
      保存位置: row.保存位置.trim(),
      负责人: row.负责人.trim(),
    }))
    .filter((row) => row.标本编号)
  if (!items.length) {
    modalError.value = '请至少填写一条标本编号'
    return
  }
  if (items.some((row) => !row.制作方法)) {
    modalError.value = '每条标本都必须填写制作方法'
    return
  }
  submitting.value = true
  try {
    const result = await createLinkedSpecimens({ sample_id: Number(form.sample_id), items })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message || `已登记 ${items.length} 条标本`)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

// ------------------------------------------------------------- 来源号 / 箱号
function openSourceModal(group: LineageGroup) {
  activeGroup.value = group
  openModal('source', {
    新来源号: String(group.来源号 || group.领件号 || ''),
    换号原因: '',
    操作人: String(group.经办人 || group.负责人 || '样本经办人'),
  })
}

async function submitSource() {
  if (!activeGroup.value) return
  modalError.value = ''
  if (!form['新来源号'] || !form['换号原因']) {
    modalError.value = '新来源号与换号原因均为必填，改号必须留痕'
    return
  }
  submitting.value = true
  try {
    const result = await correctSampleSource(activeGroup.value.id, {
      新来源号: String(form['新来源号']),
      换号原因: String(form['换号原因']),
      操作人: String(form['操作人'] || '样本经办人'),
    })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

function openBoxModal(group: LineageGroup) {
  activeGroup.value = group
  openModal('box', {
    新箱号: String(group.箱号 || ''),
    更正原因: '',
    操作人: '档案员',
  })
}

async function submitBox() {
  if (!activeGroup.value) return
  modalError.value = ''
  if (!form['新箱号']) {
    modalError.value = '请填写更正后的箱号'
    return
  }
  submitting.value = true
  try {
    const result = await correctSampleBox(activeGroup.value.id, {
      新箱号: String(form['新箱号']),
      更正原因: String(form['更正原因'] || ''),
      操作人: String(form['操作人'] || '档案员'),
    })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

// ------------------------------------------------------------- 移位 / 改号
function openRelocate(sp: LineageRow, group: LineageGroup) {
  activeSpecimen.value = sp
  activeGroup.value = group
  openModal('relocate', {
    新位置: String(sp.保存位置 || ''),
    新收件人: String(sp['当前收件人'] || sp.归属人 || ''),
    操作人: '库管人员',
    移位原因: '',
  })
}

async function submitRelocate() {
  if (!activeSpecimen.value) return
  modalError.value = ''
  if (!form['新位置'] && !form['新收件人']) {
    modalError.value = '移位至少填写新位置或新收件人'
    return
  }
  submitting.value = true
  try {
    const result = await relocateSpecimen(activeSpecimen.value.id, {
      新位置: String(form['新位置'] || ''),
      新收件人: String(form['新收件人'] || ''),
      操作人: String(form['操作人'] || '库管人员'),
      移位原因: String(form['移位原因'] || ''),
    })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

function openSpecimenRenumber(sp: LineageRow) {
  activeSpecimen.value = sp
  openModal('renumber', {
    新标本编号: String(sp.标本编号 || ''),
    改号原因: '',
    操作人: '标本管理员',
  })
}

async function submitSpecimenRenumber() {
  if (!activeSpecimen.value) return
  modalError.value = ''
  if (!form['新标本编号'] || !form['改号原因']) {
    modalError.value = '新标本编号与改号原因均为必填'
    return
  }
  submitting.value = true
  try {
    const result = await renumberSpecimen(activeSpecimen.value.id, {
      新标本编号: String(form['新标本编号']),
      改号原因: String(form['改号原因']),
      操作人: String(form['操作人'] || '标本管理员'),
    })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

// ------------------------------------------------------------- 签收 / 补报
function openReceipt(group: LineageGroup, type: '签收原件' | '补报') {
  activeGroup.value = group
  openModal('receipt', {
    type,
    经办人: String(group.经办人 || group.负责人 || '样本经办人'),
    备注: '',
    补报内容: '',
  })
}

async function submitReceipt() {
  if (!activeGroup.value) return
  modalError.value = ''
  if (form['type'] === '补报' && !form['补报内容']) {
    modalError.value = '补报必须填写补报内容'
    return
  }
  submitting.value = true
  try {
    const result = await recordSampleReceipt(activeGroup.value.id, {
      type: String(form['type']),
      经办人: String(form['经办人'] || '样本经办人'),
      备注: String(form['备注'] || ''),
      补报内容: String(form['补报内容'] || ''),
    })
    if (!result.ok) throw new Error(result.message)
    modal.value = ''
    flash(result.message)
    await reload()
  } catch (error) {
    modalError.value = errMsg(error)
  } finally {
    submitting.value = false
  }
}

// ------------------------------------------------------------- 台账 / 追溯
async function toggleLedger(group: LineageGroup) {
  if (ledgerOpenId.value === group.id) {
    ledgerOpenId.value = null
    return
  }
  ledgerOpenId.value = group.id
  if (!ledgerMap.value[group.id]) {
    try {
      ledgerMap.value[group.id] = await fetchSampleLedger(group.id)
    } catch (error) {
      pageError.value = errMsg(error)
    }
  }
}

function eventSummary(event: LineageRow): string {
  if (event.标本编号 && Array.isArray(event.标本编号)) return `标本：${event.标本编号.join('、')}`
  if (event.标本编号) return `标本：${event.标本编号}`
  if (event.摘要) return String(event.摘要)
  if (event.换号原因) return `旧领件号 ${event.旧领件号} → ${event.新来源号}；${event.换号原因}`
  if (event.新收件人) return `${event.旧位置 || ''}/${event.旧收件人 || ''} → ${event.新位置 || ''}/${event.新收件人}`
  return ''
}

async function openTrace(sp: LineageRow) {
  activeSpecimen.value = sp
  traceData.value = null
  modal.value = 'trace'
  traceLoading.value = true
  try {
    traceData.value = await fetchSpecimenTrace(sp.id)
  } catch (error) {
    pageError.value = errMsg(error)
  } finally {
    traceLoading.value = false
  }
}

async function acknowledge(h: LineageRow) {
  try {
    const result = await acknowledgeHandover(h.id, { 操作人: '标本制作室' })
    if (!result.ok) throw new Error(result.message)
    flash(result.message)
    await reload()
    if (ledgerOpenId.value !== null) {
      const id = ledgerOpenId.value
      ledgerMap.value[id] = await fetchSampleLedger(id)
    }
  } catch (error) {
    pageError.value = errMsg(error)
  }
}

// ------------------------------------------------------------- 交接下发
function makeDispatchKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `HO-${crypto.randomUUID()}`
  }
  return `HO-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function openDispatch() {
  if (!selectedSpecimens.value.length) return
  // 固定打开确认框时的勾选快照（含 revision 与归属指纹）。
  pinned.value = selectedSpecimens.value.map((sp) => ({ ...sp }))
  dispatchForm.经办人 = ''
  dispatchForm.收件方 = '标本制作室'
  dispatchForm.备注 = ''
  dispatchKey.value = makeDispatchKey()
  dispatchError.value = ''
  dispatchNetworkError.value = false
  dispatchConflict.value = false
  dispatchConflicts.value = []
  modal.value = 'dispatch'
}

function closeDispatch() {
  if (dispatchBusy.value) return
  modal.value = ''
  dispatchError.value = ''
}

function refreshAfterConflict() {
  modal.value = ''
  dispatchError.value = ''
  selectedIds.value = []
  void reload()
}

async function submitDispatch(retry = false) {
  if (!pinned.value.length) return
  dispatchError.value = ''
  dispatchNetworkError.value = false
  dispatchConflict.value = false
  dispatchConflicts.value = []
  dispatchBusy.value = true
  try {
    const body = {
      idempotency_key: dispatchKey.value,
      operator: dispatchForm.经办人 || defaultOperator.value,
      recipient: dispatchForm.收件方 || '标本制作室',
      remark: dispatchForm.备注,
      items: pinned.value.map((sp) => ({
        specimen_id: sp.id,
        revision: sp.revision,
        标本编号: sp.标本编号,
        snapshot: {
          保存位置: String(sp.保存位置 || ''),
          当前收件人: String(sp['当前收件人'] || sp.归属人 || ''),
          交接状态: String(sp.交接状态 || '未交接'),
        },
      })),
    }
    const result = await createHandover(body)
    if (!result.ok) {
      const details = result.details as { conflicts?: Array<Record<string, any>> } | undefined
      dispatchConflicts.value = details?.conflicts ?? []
      dispatchConflict.value = result.code === 'OWNERSHIP_CHANGED' || dispatchConflicts.value.length > 0
      dispatchError.value = result.message
      return
    }
    flash(result.message)
    modal.value = ''
    // 成功（含幂等重试返回原记录）后清除本次勾选并刷新台账。
    const pinnedIds = new Set(pinned.value.map((sp) => sp.id))
    selectedIds.value = selectedIds.value.filter((id) => !pinnedIds.has(id))
    pinned.value = []
    await reload()
  } catch (error) {
    // 典型为交接回包断开/网络失败：事务可能已在服务端提交，保留同一幂等键供重试。
    dispatchNetworkError.value = true
    dispatchError.value = `${errMsg(error)}。交接可能已在服务端落账，请用同一交接键重新提交，系统不会重复写入。`
  } finally {
    dispatchBusy.value = false
  }
}

onMounted(() => {
  void reload()
})
</script>

<style scoped>
.lineage-filter {
  align-items: flex-end;
}
.banner {
  padding: 10px 12px;
  border-radius: 8px;
  margin: 8px 0;
}
.notice.success {
  background: #e7f4ec;
  border: 1px solid #b9dcc6;
  color: #1d6b43;
}
.notice.warn {
  background: #fdf3e3;
  border: 1px solid #ecd2a3;
  color: #8a5a17;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  align-items: center;
  padding: 10px 12px;
  border-radius: 8px;
  margin: 10px 0;
  font-size: 13px;
}
.same-name-item {
  display: inline-flex;
  gap: 4px;
  flex-wrap: wrap;
}
.dispatch-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 16px;
  margin: 14px 0;
  position: sticky;
  top: 8px;
  z-index: 5;
  box-shadow: 0 4px 14px rgb(25 46 39 / 8%);
}
.selected-count {
  font-size: 18px;
  color: var(--brand);
  font-family: 'IBM Plex Mono', monospace;
}
.dispatch-bar-actions {
  display: flex;
  gap: 8px;
}
.lineage-group {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
  margin: 16px 0;
}
.group-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.group-title {
  margin: 0;
  font-size: 17px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.group-actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.badge {
  display: inline-block;
  font-size: 12px;
  font-weight: 400;
  color: #344e40;
  background: #e6ede7;
  border: 1px solid #cfdbd5;
  border-radius: 999px;
  padding: 2px 10px;
  white-space: nowrap;
}
.badge.warn {
  background: #fbeed7;
  border-color: #e6c98f;
  color: #8a5a17;
  font-weight: 600;
}
.receipt-badge {
  background: #e7f4ec;
  border-color: #b9dcc6;
  color: #1d6b43;
}
.history-box {
  background: #faf7ef;
  border: 1px solid #ecd2a3;
  border-radius: 8px;
  padding: 10px 12px;
  margin: 8px 0 12px;
}
.history-box h4 {
  margin: 0 0 6px;
  font-size: 13px;
  color: #8a5a17;
}
.box-history {
  background: #f1f6f2;
  border-color: #b9dcc6;
}
.history-item {
  font-size: 13px;
  line-height: 1.8;
  color: #374151;
}
.old-no {
  color: #b42318;
  font-family: 'IBM Plex Mono', monospace;
}
.history-tag {
  display: inline-block;
  font-size: 11px;
  background: #b54708;
  color: #fff;
  border-radius: 4px;
  padding: 0 6px;
  margin-right: 6px;
}
.history-tag.box {
  background: #175849;
}
.specimen-scroll {
  margin: 0;
}
.col-check {
  width: 42px;
  text-align: center;
}
.spec-check {
  width: 16px;
  height: 16px;
  cursor: pointer;
  accent-color: var(--brand);
}
.at-time-no {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  color: #173c32;
}
.renamed-tag {
  display: inline-block;
  margin-left: 6px;
  font-size: 11px;
  background: #fdecec;
  color: #b42318;
  border-radius: 4px;
  padding: 0 6px;
}
.status-pill {
  display: inline-block;
  font-size: 12px;
  border-radius: 999px;
  padding: 2px 10px;
  background: #eef2f7;
  color: #475569;
  white-space: nowrap;
}
.status-pill[data-status='已下发'] {
  background: #e8f0fe;
  color: #1f4fb8;
}
.status-pill[data-status='已交接'] {
  background: #e7f4ec;
  color: #1d6b43;
}
.status-pill[data-status='已回包'] {
  background: #e7f4ec;
  color: #1d6b43;
}
.muted {
  color: var(--muted);
}
.small {
  font-size: 12px;
}
.mono {
  font-family: 'IBM Plex Mono', monospace;
}
.loading-line {
  padding: 16px;
  color: var(--muted);
}
.empty-state.big {
  padding: 32px;
  text-align: center;
}
.reverse-section,
.handover-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
  margin: 16px 0;
}
.reverse-section h3,
.handover-panel h3 {
  margin: 0 0 12px;
  font-size: 18px;
}
.item-chip {
  display: inline-block;
  margin: 2px 6px 2px 0;
  font-size: 12px;
  white-space: nowrap;
}
.wide-modal {
  width: min(880px, 100%);
}
.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 14px;
}
.create-field.full {
  grid-column: 1 / -1;
}
.spec-row {
  border: 1px dashed var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin: 10px 0;
}
.spec-row h4 {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--muted);
}
.small-btn {
  min-height: 32px;
  padding: 2px 10px;
  font-size: 12px;
}
.ledger-box {
  border-top: 1px solid var(--border);
  margin-top: 12px;
  padding-top: 12px;
}
.ledger-box h4 {
  margin: 0 0 10px;
}
.ledger-grid {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 16px;
}
.ledger-grid h5 {
  margin: 0 0 8px;
  font-size: 13px;
  color: #344e40;
}
.compact th,
.compact td {
  padding: 6px 8px;
  font-size: 12px;
}
.event-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 260px;
  overflow-y: auto;
}
.event-list li {
  font-size: 12px;
  line-height: 1.7;
  border-bottom: 1px solid #f0f2f5;
  padding: 4px 0;
}
.event-time {
  color: var(--muted);
  font-family: 'IBM Plex Mono', monospace;
  margin-right: 8px;
}
.event-action {
  font-weight: 600;
  margin-right: 8px;
  color: #173c32;
}
.event-summary {
  color: #475569;
}
.trace-grid {
  display: grid;
  grid-template-columns: 130px 1fr;
  gap: 6px 12px;
  margin: 0 0 12px;
}
.trace-grid dt {
  font-size: 12px;
  color: var(--muted);
}
.trace-grid dd {
  margin: 0;
  font-size: 13px;
}
.conflict-list {
  display: block;
  margin-top: 6px;
}
.conflict-item {
  display: block;
  font-size: 12px;
  color: #b42318;
}
@media (max-width: 900px) {
  .form-grid,
  .ledger-grid {
    grid-template-columns: 1fr;
  }
  .dispatch-bar {
    position: static;
  }
}
</style>
