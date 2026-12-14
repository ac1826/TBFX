// Customer summary uses the existing sales detail (no second data payload).
function collectCustomerSummary(source) {
  const groups = new Map();
  for (const row of source) {
    if (!row.mcid) continue;
    let customer = groups.get(row.mcid);
    if (!customer) {
      customer = {id:row.mcid, name:row.mcn || row.mcid, period:'', sales:0, margin:0, base:0,
        ka:row.mcid.startsWith('MKA_RKA:'), distributor:false, ecommerce:false};
      groups.set(row.mcid, customer);
    }
    if (row.mo >= customer.period && row.mcn) {
      customer.name = row.mcn;
      customer.period = row.mo;
    }
    customer.sales += Number(row.inc || 0);
    customer.margin += Number(row.nm || 0);
    customer.base += Number(row.ni || 0) - Number(row.ad || 0);
    customer.ka ||= row.ch === 'KA';
    customer.ecommerce ||= row.ch === '电商';
    customer.distributor ||= Boolean(row.ch && !['KA','电商','未映射'].includes(row.ch));
  }
  return groups;
}

function customerSummaryMetrics(customer, baseline) {
  const rate = row => row && Math.abs(row.base) > 1e-10 ? row.margin / row.base : null;
  const growth = (now, before) => Math.abs(before) > 1e-10 ? (now - before) / Math.abs(before) : null;
  const currentRate = rate(customer);
  const priorRate = rate(baseline);
  return {
    sales:customer.sales, salesYoy:growth(customer.sales, baseline?.sales),
    margin:customer.margin, marginYoy:growth(customer.margin, baseline?.margin),
    rate:currentRate, rateYoy:currentRate === null || priorRate === null ? null : currentRate - priorRate
  };
}

function rankCustomerSummary(rows) {
  return [...collectCustomerSummary(rows).values()].filter(customer => customer.sales > 0)
    .sort((a,b) => b.sales - a.sales || a.id.localeCompare(b.id)).slice(0,20);
}

function customerType(customer) {
  return customer.ka ? 'KA' : customer.distributor ? '经销' : customer.ecommerce ? '电商' : '—';
}

function customerSummaryData(rows, selectedPeriods, availablePeriods, getPriorRows) {
  const latestYear = availablePeriods.at(-1)?.slice(0, 4);
  const periods = selectedPeriods.length ? [...selectedPeriods].sort() :
    availablePeriods.filter(period => period.startsWith(latestYear + '.'));
  const periodSet = new Set(periods);
  const priorPeriods = periods.map(period => String(Number(period.slice(0, 4)) - 1) + period.slice(4));
  const available = new Set(availablePeriods);
  const comparable = priorPeriods.length > 0 && priorPeriods.every(period => available.has(period));
  const current = rows.filter(row => periodSet.has(row.mo));
  const prior = comparable ? collectCustomerSummary(getPriorRows(priorPeriods)) : new Map();
  const top = rankCustomerSummary(current).map(customer => {
      return {
        id:customer.id, name:customer.name,
        type:customerType(customer),
        ...customerSummaryMetrics(customer, prior.get(customer.id))
      };
    });
  return {top, periods, priorPeriods:comparable ? priorPeriods : [], defaultPeriod:!selectedPeriods.length};
}

const CUSTOMER_MONTHS_2026 = Array.from({length:12}, (_, index) => `2026.${String(index + 1).padStart(2, '0')}`);

function customerSummaryByMonth(rows, selectedPeriods, availablePeriods, getPriorRows) {
  const selected = new Set(selectedPeriods);
  const periods = CUSTOMER_MONTHS_2026.filter(period => !selected.size || selected.has(period));
  const activePeriods = new Set(periods);
  const current = rows.filter(row => activePeriods.has(row.mo));
  const allowed = new Set(availablePeriods);
  const priorPeriods = new Set(periods.map(period => `2025${period.slice(4)}`).filter(period => allowed.has(period)));
  const baseline = priorPeriods.size ? getPriorRows([...priorPeriods]) : [];
  const top = rankCustomerSummary(current);
  const ids = new Set(top.map(customer => customer.id));
  const monthly = new Map();
  for (const row of [...current, ...baseline]) {
    if (!ids.has(row.mcid)) continue;
    if (!monthly.has(row.mo)) monthly.set(row.mo, []);
    monthly.get(row.mo).push(row);
  }
  const rollups = new Map([...monthly].map(([period, detail]) => [period, collectCustomerSummary(detail)]));
  return top.map(customer => ({
    name:customer.name, type:customerType(customer),
    months:CUSTOMER_MONTHS_2026.map(period => {
      const detail = rollups.get(period)?.get(customer.id);
      return detail ? customerSummaryMetrics(detail, rollups.get(`2025${period.slice(4)}`)?.get(customer.id)) : null;
    })
  }));
}

function customerSummaryRuntime() {
  const wrap = document.querySelector('.wrap');
  if (!wrap || document.getElementById('customer-summary')) return;
  const section = document.createElement('section');
  section.id = 'customer-summary';
  section.className = 'panel customer-summary';
  section.setAttribute('aria-labelledby', 'customer-summary-title');
  section.innerHTML = `
    <div class="panel-head">
      <h2 id="customer-summary-title">前20大客户信息汇总</h2>
      <span class="panel-note">按销额排名 · 金额：千元 · pp：百分点</span>
    </div>
    <p class="customer-summary-period" role="status"></p>
    <p class="customer-summary-scroll-note">横向滑动查看全部指标</p>
    <div class="table-wrap customer-summary-scroll" tabindex="0" role="region" aria-labelledby="customer-summary-title">
      <table aria-labelledby="customer-summary-title">
        <thead>
          <tr><th scope="col" rowspan="2" class="customer-rank-col">排名</th><th scope="col" rowspan="2" class="customer-name-col">客户名称</th>
            <th scope="col" rowspan="2">类型</th>
            ${CUSTOMER_MONTHS_2026.map((_, index) => `<th scope="colgroup" colspan="6" class="month-start">${index + 1}月</th>`).join('')}
          </tr>
          <tr>${CUSTOMER_MONTHS_2026.map(() => ['销额','销额同比','净边贡','净边贡同比','净边贡率','净边贡率同比']
            .map((label, index) => `<th scope="col"${index ? '' : ' class="month-start"'}>${label}</th>`).join('')).join('')}</tr>
        </thead>
        <tbody></tbody>
      </table>
    </div>`;
  const style = document.createElement('style');
  style.textContent = `
    .customer-summary { min-width:0; }
    .customer-summary .panel-head { flex-wrap:wrap; align-items:baseline; }
    .customer-summary .panel-note { text-align:left; }
    .customer-summary-period { margin:8px 0 12px; color:var(--muted); font-size:13px; line-height:1.5; }
    .customer-summary-scroll { max-height:none; container-type:inline-size; }
    .customer-summary-scroll:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
    .customer-summary table { width:max-content; min-width:100%; font-variant-numeric:tabular-nums; }
    .customer-summary :is(th,td) { position:static; padding:6px 8px; line-height:1.35; text-align:right; }
    .customer-summary thead th { text-align:center; }
    .customer-summary .customer-rank-col { position:sticky; left:0; z-index:2; width:42px; min-width:42px; text-align:center; background:#f8fafc; }
    .customer-summary .customer-name-col { position:sticky; left:42px; z-index:2; width:166px; min-width:166px; text-align:left; background:#f8fafc; white-space:normal; overflow-wrap:anywhere; }
    .customer-summary .month-start { border-left:1px solid var(--line); }
    .customer-summary tbody tr:nth-child(even) { background:#f8fafc; }
    .customer-summary tbody tr:hover { background:#eef8f8; }
    .customer-summary .customer-type { display:inline-block; padding:2px 7px; border-radius:4px;
      background:#eef2f7; color:#475569; font-size:12px; }
    .customer-summary .customer-type-ka { background:#e5f5ef; color:#086656; }
    .customer-summary .customer-empty { text-align:center !important; padding:24px; }
    .customer-summary .negative { color:#b4232c; }
    .customer-summary-scroll-note { display:none; margin:0 0 8px; font-size:12px; color:var(--muted); }
    @media (max-width:820px) {
      .customer-summary-scroll-note { display:block; }
      .customer-summary .customer-name-col { width:122px; min-width:122px; }
    }
  `;
  document.head.append(style);
  wrap.append(section);
  const periodLabel = section.querySelector('.customer-summary-period');
  const body = section.querySelector('tbody');
  const money = new Intl.NumberFormat('zh-CN', {maximumFractionDigits:0});
  const priorRows = periods => currentScopeRows(currentRows(periods));
  function draw(rows) {
    const data = customerSummaryByMonth(currentScopeRows(rows), getMultiValues('monthFilter'), MONTH_ORDER, priorRows);
    periodLabel.textContent = `2026年1–12月 · ${currentScopeLabel()} · — 表示无数据或无可比值`;
    const add = (tr, value, {header=false, className=''} = {}) => {
      const cell = document.createElement(header ? 'th' : 'td');
      if (header) cell.scope = 'row';
      cell.textContent = value;
      cell.className = className;
      tr.append(cell);
      return cell;
    };
    const delta = (tr, value, suffix) => {
      if (value === null) { add(tr, '—'); return; }
      const rounded = Number((value * 100).toFixed(1));
      add(tr, (rounded > 0 ? '+' : '') + rounded.toFixed(1) + suffix,
        {className:rounded > 0 ? 'positive' : rounded < 0 ? 'negative' : ''});
    };
    const fragment = document.createDocumentFragment();
    data.forEach((customer,index) => {
      const tr = document.createElement('tr');
      add(tr, String(index + 1).padStart(2,'0'), {className:'customer-rank-col'});
      add(tr, customer.name, {header:true, className:'customer-name-col'});
      const type = document.createElement('span');
      type.className = 'customer-type' + (customer.type === 'KA' ? ' customer-type-ka' : '');
      type.textContent = customer.type;
      add(tr, '').append(type);
      for (const month of customer.months) {
        add(tr, month ? money.format(month.sales) : '—', {className:'month-start'});
        delta(tr, month?.salesYoy ?? null, '%');
        add(tr, month ? money.format(month.margin) : '—');
        delta(tr, month?.marginYoy ?? null, '%');
        add(tr, month?.rate == null ? '—' : (month.rate * 100).toFixed(1) + '%');
        delta(tr, month?.rateYoy ?? null, ' pp');
      }
      fragment.append(tr);
    });
    if (!data.length) {
      const tr = document.createElement('tr');
      add(tr, '当前筛选没有可排名的客户销额。', {className:'customer-empty'}).colSpan = 3 + CUSTOMER_MONTHS_2026.length * 6;
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
  }
  const previous = renderCustomerRank;
  renderCustomerRank = function(rows) {
    previous(rows);
    draw(rows);
  };
  draw(currentRows());
}

if (typeof module !== 'undefined') module.exports = {customerSummaryData, customerSummaryByMonth};
