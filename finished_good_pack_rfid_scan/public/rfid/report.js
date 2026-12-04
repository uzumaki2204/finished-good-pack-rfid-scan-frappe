(() => {
  'use strict';
  const API = 'finished_good_pack_rfid_scan.reporting.';
  const t = window.RfidReportText;
  const pending = t('pending');
  const locale = String(window.frappe?.boot?.lang || document.documentElement.lang || 'vi').startsWith('vi') ? 'vi-VN' : 'en-US';
  const number = new Intl.NumberFormat(locale);
  const dates = new Intl.DateTimeFormat(locale, {timeZone: 'Asia/Ho_Chi_Minh', dateStyle: 'short', timeStyle: 'medium'});
  const text = value => value === null || value === undefined || value === '' ? '—' : String(value);
  const stamp = value => value ? dates.format(new Date(value)) : '—';
  const count = value => value == null ? pending : number.format(value);
  const node = (tag, content, className) => {
    const el = document.createElement(tag);
    if (content !== undefined) el.textContent = content;
    if (className) el.className = className;
    return el;
  };
  const button = (label, action, className = 'btn btn-default btn-sm') => {
    const el = node('button', label, className); el.type = 'button'; el.onclick = action; return el;
  };
  const iconButton = (label, iconPath, action) => {
    const el = button('', action, 'btn btn-default rfid-report-action');
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    for (const [key, value] of Object.entries({width:16,height:16,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'})) icon.setAttribute(key,value);
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d',iconPath);
    icon.append(path); el.append(icon,node('span',label)); return el;
  };
  const printButton = action => iconButton(t('print'),'M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v7H6zM18 12h.01',action);
  const refreshButton = action => iconButton(t('refresh'),'M20 7v5h-5M4 17v-5h5M6.1 6.1A8 8 0 0 1 19.7 10M4.3 14A8 8 0 0 0 17.9 17.9',action);
  const viewButton = action => iconButton(t('view'),'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',action);
  const backButton = action => iconButton(t('back'),'M19 12H5m6-6-6 6 6 6',action);
  let searchId = 0;
  const searchable = (wrap, name, placeholder) => {
    const el = node('input',undefined,'form-control');el.type='text';el.name=name;el.placeholder=placeholder;el.autocomplete='off';
    const list = node('datalist');list.id=`rfid-filter-search-${++searchId}`;el.setAttribute('list',list.id);el._choices=list;
    el.oninput=()=>el.setCustomValidity('');
    el.validateChoice=()=>{el.setCustomValidity(!el.value || Array.from(list.options).some(o=>o.value===el.value)?'':t('choice'));return el.reportValidity();};
    wrap.append(el,list);return el;
  };
  const call = async (method, args = {}) => {
    const response = await frappe.call({method: API + method, args, type: 'GET'});
    if (!response || response.exc || response.message === undefined) throw new Error(t('loadError'));
    return response.message;
  };
  const overviewColumns = [
    ['company',t('company')], ['orderNos','PO', v => v.join(', ')], ['bookingIds','Booking', v => v.join(', ')],
    ['status',t('status'), v => v === 'Completed' ? t('completed') : t('active')],
    ['vehicle',t('vehicle')], ['driver',t('driver')], ['note',t('note')],
    ['startedAt',t('started'),stamp], ['completedAt',t('finished'),stamp],
    ['scannedItems',t('scannedItems'),count], ['plannedItems',t('plannedItems'),count], ['metalChecked',t('metal'),count],
    ['scannedBoxes',t('scannedBoxes'),count], ['plannedBoxes',t('plannedBoxes'),count], ['device',t('device')], ['sessionId',t('sessionId')]
  ];
  const detailColumns = [
    ['booking','Booking'], ['po','PO'], ['do','DO'], ['item',t('item')], ['marketCode',t('marketCode')],
    ['marketName',t('marketName')], ['colorCode',t('colorCode')], ['colorName',t('colorName')], ['sizeCode',t('sizeCode')],
    ['sizeName',t('sizeName')], ['metal',t('metal')], ['box',t('box')], ['boxCode',t('boxCode')],
    ['rfid','RFID'], ['scannedAt',t('scannedAt'),stamp]
  ];
  function table(columns, rows, onOpen) {
    const scroll = node('div', undefined, 'rfid-report-table');
    const tableEl = node('table', undefined, 'table table-bordered');
    const header = node('tr');
    if (onOpen) header.append(node('th',t('details')));
    columns.forEach(([, label]) => {const th = node('th', label); th.scope = 'col'; header.append(th);});
    const head = node('thead'); head.append(header); tableEl.append(head);
    const body = node('tbody');
    rows.forEach(row => {
      const tr = node('tr');
      if (onOpen) {const td = node('td'); td.append(viewButton(() => onOpen(row.sessionId))); tr.append(td);}
      columns.forEach(([key,, format]) => tr.append(node('td', text(format ? format(row[key]) : row[key]))));
      body.append(tr);
    });
    if (!rows.length) {const td = node('td',t('empty')); td.colSpan = columns.length + (onOpen ? 1 : 0); const tr = node('tr');tr.append(td);body.append(tr);}
    tableEl.append(body); scroll.append(tableEl); return scroll;
  }
  function pager(data, change, pageSizeControl) {
    const row = node('div', undefined, 'rfid-report-pager');
    const previous = button(t('previous'), () => change(data.page - 1)); previous.disabled = data.page <= 1;
    const next = button(t('next'), () => change(data.page + 1)); next.disabled = data.page * data.pageSize >= data.total;
    row.append(node('span', t('pages', {total:number.format(data.total),page:data.page,pages:Math.max(1,Math.ceil(data.total/data.pageSize))})));
    const controls = node('div', undefined, 'rfid-report-page-controls');
    if (pageSizeControl) controls.append(pageSizeControl);
    controls.append(previous, next);row.append(controls);
    return row;
  }
  function mount(page) {
    const root = node('div', undefined, 'rfid-report'); page.main.append(root);
    const pageHead = root.closest('.page-container')?.querySelector('.page-head');
    pageHead?.classList.add('rfid-report-page-head');
    const setHeading = detail => page.set_title(t(detail ? 'detailTitle' : 'overviewTitle'));
    const filters = node('form', undefined, 'rfid-report-filters');
    const fields = {};
    const now = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Ho_Chi_Minh',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    const input = (key,label,type='text',value='') => {
      const wrap = node('label',label);
      if(type==='search'){const el=searchable(wrap,key,t('search',{label}));filters.append(wrap);fields[key]=el;return el;}
      const el = node(type === 'select' ? 'select':'input', undefined, 'form-control');
      if (type !== 'select') el.type = type;
      el.name = key; el.value = value; wrap.append(el); filters.append(wrap); fields[key] = el; return el;
    };
    input('from_date',t('from'),'date',now.slice(0,8)+'01'); input('to_date',t('to'),'date',now);
    input('company',t('company'),'select'); input('device',t('device'),'select'); input('status',t('status'),'select');
    input('booking','Booking','search'); input('po','PO','search');
    const option = (select,label,value='') => {if(select._choices && !value)return;const el = node('option',label);el.value = value;(select._choices||select).append(el);};
    option(fields.company,t('allCompany')); option(fields.device,t('allDevice'));
    option(fields.status,t('allStatus')); option(fields.booking,t('allBooking')); option(fields.po,t('allPo'));
    const load = refreshButton(() => overview(1));
    const print = printButton(() => {}); print.disabled = true;
    const filterActions = node('div', undefined, 'rfid-report-filter-actions');
    filterActions.append(load,print); filters.append(filterActions);
    const info = node('p','','text-danger'); info.hidden = true;
    const exportNotice = node('div',undefined,'rfid-report-export-status');exportNotice.setAttribute('role','status');exportNotice.hidden=true;
    const content = node('section'); root.append(filters,info,exportNotice,content);
    let request = 0, optionRequest = 0, selected = null, overviewPage = 1, devices = [], detailFilters = {}, detailPageSize = 100;
    const detailChoices = new Map(), detailSummaries = new Map();
    async function printReport(args) {
      exportNotice.hidden=false;exportNotice.replaceChildren(node('span',t('exportQueued')));
      try {
        const response=await frappe.call({method:'finished_good_pack_rfid_scan.report_export.start_export',args,type:'POST'});
        if(!response?.message?.exportId)throw new Error(t('exportFailed'));
        const exportId=response.message.exportId;
        async function poll() {
          try {
            const result=await frappe.call({method:'finished_good_pack_rfid_scan.report_export.export_status',args:{export_id:exportId},type:'GET'});
            const data=result?.message;
            if(data?.status==='Ready'){
              exportNotice.replaceChildren(node('span',t('exportReady')),button(t('exportDownload'),()=>window.open(data.downloadUrl,'_blank','noopener')));
            }else if(data?.status==='Failed')exportNotice.replaceChildren(node('span',data.error||t('exportFailed')));
            else if(data?.status==='Queued'||data?.status==='Running'){
              exportNotice.replaceChildren(node('span',t(data.status==='Queued'?'exportQueued':'exportRunning')));
              window.setTimeout(poll,2000);
            }else throw new Error(t('exportStatusError'));
          }catch {exportNotice.replaceChildren(node('span',t('exportStatusError')),button(t('retry'),poll));}
        }
        poll();
      }catch {exportNotice.replaceChildren(node('span',t('exportFailed')),button(t('retry'),()=>printReport(args)));}
    }
    function error(target, action) {target.replaceChildren(node('p',t('dataError'),'text-danger'),button(t('retry'),action));}
    async function refreshOptions() {
      const seq=++optionRequest;
      const scope=Object.fromEntries(['from_date','to_date','company','device','status'].map(key=>[key,fields[key].value]));
      if(!scope.from_date||!scope.to_date||scope.from_date>scope.to_date)return;
      try {
        const data=await call('options',scope);if(seq!==optionRequest)return;
        const replace=(field,label,rows,read)=>{
          const previous=field.value;
          (field._choices||field).replaceChildren();option(field,t(label));
          rows.forEach(row=>{const [value,display]=read(row);option(field,display,value);});
          if(field._choices){field.value=rows.some(row=>read(row)[0]===previous)?previous:'';}
          else field.value=rows.some(row=>read(row)[0]===previous)?previous:'';
        };
        replace(fields.company,'allCompany',data.companies,row=>[row.name,row.company_name||row.name]);
        devices=data.devices;
        replace(fields.device,'allDevice',devices,row=>[row.name,row.device_name||row.name]);
        replace(fields.status,'allStatus',data.statuses,row=>[row,row==='Completed'?t('completed'):t('active')]);
        replace(fields.booking,'allBooking',data.bookings,row=>[row,row]);
        replace(fields.po,'allPo',data.orders,row=>[row,row]);
        info.hidden=true;info.textContent='';
      }catch {if(seq===optionRequest){info.hidden=selected!==null;info.textContent=t('optionsError');}}
    }
    async function overview(pageIndex=1) {
      if(![fields.booking,fields.po].every(el=>el.validateChoice())) return;
      const seq = ++request; selected = null; overviewPage = pageIndex; setHeading(false); root.classList.remove("rfid-report-detail");
      filters.hidden = false; info.hidden = !info.textContent; print.disabled = true; content.replaceChildren(node('p',t('loading')));
      const args = Object.fromEntries(Object.entries(fields).map(([key,el]) => [key, el.value.trim()]));
      if (!args.from_date || !args.to_date || args.from_date > args.to_date) {content.replaceChildren(node('p',t('datesInvalid'),'text-danger'));return;}
      try {
        const data = await call('overview', {...args,page:pageIndex}); if(seq !== request) return;
        print.onclick = () => printReport(args); print.disabled = false;
        content.replaceChildren(table(overviewColumns,data.items,open),pager(data,overview));
      } catch {if(seq === request) error(content,()=>overview(pageIndex));}
    }
    async function open(id,pageIndex=1) {
      if (selected !== id) detailFilters = {};
      const appliedDetailFilters = {...detailFilters};
      const seq = ++request; selected = id; setHeading(true); root.classList.add("rfid-report-detail"); filters.hidden = true; info.hidden = true;
      content.replaceChildren(node('p',t('detailLoading')));
      try {
        const data = await call('detail',{session_id:id,page:pageIndex,page_size:detailPageSize,
          include_filter_options:detailChoices.has(id)?0:1,include_summary:detailSummaries.has(id)?0:1,
          ...appliedDetailFilters}); if(seq !== request) return;
        if(data.filterOptions)detailChoices.set(id,data.filterOptions);
        data.filterOptions=detailChoices.get(id)||{};
        if(data.session)detailSummaries.set(id,data.session);
        const header = node('div',undefined,'rfid-report-actions'); header.append(backButton(()=>overview(overviewPage)),refreshButton(()=>{detailChoices.delete(id);detailSummaries.delete(id);open(id,pageIndex);}),printButton(()=>printReport({session_id:id,...appliedDetailFilters})));
        const session = detailSummaries.get(id);
        const completed = session.status === 'Completed';
        const heading = node('div',undefined,'rfid-detail-heading');
        const headingText = node('div');
        headingText.append(node('span',t('sessionDetail'),'rfid-detail-eyebrow'),node('h3',session.bookingIds.join(', ') || t('session')));
        heading.append(headingText,node('span',t(completed?'completed':'active'),`rfid-status ${completed?'is-completed':'is-active'}`));
        const metrics = node('div',undefined,'rfid-detail-metrics');
        const metric = (label,value,caption) => {
          const card = node('div',undefined,'rfid-detail-metric');
          card.append(node('span',label),node('strong',value),node('small',caption));metrics.append(card);
        };
        metric(t('scannedItems'),number.format(session.scannedItems ?? 0),t('plannedCount',{count:number.format(session.plannedItems ?? 0)}));
        metric(t('scannedBoxes'),number.format(session.scannedBoxes ?? 0),t('plannedBoxesCount',{count:number.format(session.plannedBoxes ?? 0)}));
        metric(t('metal'),number.format(session.metalChecked ?? 0),t('savedOnServer'));
        const details = node('div',undefined,'rfid-detail-info-grid');
        const infoCard = (label,keys) => {
          const card = node('section',undefined,'rfid-detail-card');
          const list = node('dl',undefined,'rfid-detail-fields');
          keys.forEach(key=>{
            const [,label,format] = overviewColumns.find(c=>c[0]===key);
            list.append(node('dt',label),node('dd',text(format?format(session[key]):session[key])));
          });
          card.append(node('h4',label),list);details.append(card);
        };
        infoCard(t('shipmentInfo'),['company','orderNos','bookingIds','vehicle','driver','note']);
        infoCard(t('sessionInfo'),['device','startedAt','completedAt','sessionId']);
        const photosSection = node('section',undefined,'rfid-report-photos rfid-detail-card');
        const grid = node('div',undefined,'rfid-report-gallery'); const photoStatus = node('div',undefined,'rfid-detail-empty');
        photosSection.append(node('h4',t('photos')),grid,photoStatus);
        content.replaceChildren(header,heading,metrics);
        if(!completed) content.append(node('p',t('activeNotice'),'rfid-detail-notice'));
        content.append(details);
        const records = node('section',undefined,'rfid-detail-card rfid-detail-records');
        const recordsHeading = node('div',undefined,'rfid-detail-records-heading');
        recordsHeading.append(node('h4',t('detailCount',{count:number.format(data.total)})));
        const sizeLabel = node('label',t('pageSize'),'rfid-report-page-size');
        const sizeSelect = node('select',undefined,'form-control');sizeSelect.name='page_size';
        [25,50,100,200,500].forEach(n=>option(sizeSelect,String(n),String(n)));
        sizeSelect.value=String(detailPageSize);
        sizeSelect.onchange=()=>{detailPageSize=Number(sizeSelect.value);open(id,1);};
        sizeLabel.append(sizeSelect);records.append(recordsHeading);
        const detailForm = node('form',undefined,'rfid-detail-filters');
        const detailInputs = {};
        for (const [key,label] of [['booking','Booking'],['po','PO'],['box',t('box')],['item',t('item')],['market',t('marketCode')],['color',t('colorCode')],['size',t('sizeName')],['metal',t('metal')]]) {
          const wrap = node('label',label);
          const select = ['booking','po','box'].includes(key)?searchable(wrap,key,t('search',{label})):node('select',undefined,'form-control');
          select.name = key;option(select,t('all'));
          (data.filterOptions[key] || []).forEach(v=>option(select,key==='metal'?t(v==='Y'?'checked':'unchecked'):v,v));
          if(appliedDetailFilters[key] && !(data.filterOptions[key] || []).includes(appliedDetailFilters[key])) option(select,appliedDetailFilters[key],appliedDetailFilters[key]);
          select.value=appliedDetailFilters[key] || '';detailInputs[key]=select;if(!select._choices)wrap.append(select);detailForm.append(wrap);
        }
        const applyFilters = () => {
          if(!Object.values(detailInputs).every(el=>!el.validateChoice||el.validateChoice()))return;
          detailFilters=Object.fromEntries(Object.entries(detailInputs).map(([k,el])=>[k,el.value]));open(id,1);
        };
        const filterActions = node('div',undefined,'rfid-report-actions');
        filterActions.append(iconButton(t('filter'),'M3 4h18l-7 8v7l-4 2v-9z',applyFilters),iconButton(t('clearFilter'),'M3 4h18l-7 8v4M10 21v-9M16 17l5 5m0-5-5 5',()=>{detailFilters={};open(id,1);}));
        detailForm.append(filterActions);detailForm.onsubmit=e=>{e.preventDefault();applyFilters();};records.append(detailForm);
        if(data.total) records.append(table(detailColumns,data.items),pager(data,p=>open(id,p),sizeLabel));
        else records.append(node('p',t(Object.values(appliedDetailFilters).some(Boolean)?'emptyFiltered':completed?'emptyCompleted':'emptyActive'),'rfid-detail-empty'));
        content.append(records,photosSection);
        gallery(id,seq,grid,photoStatus);
      } catch {if(seq===request) {error(content,()=>open(id,pageIndex));content.prepend(backButton(()=>overview(overviewPage)));}}
    }
    const imageUrl = (id,photo,thumbnail=false) => '/api/method/'+API+'photo_content?'+new URLSearchParams({session_id:id,photo_id:photo,thumbnail:thumbnail?'1':'0'});
    function viewer(id,photo) {
      const dialog=node('dialog',undefined,'rfid-report-viewer'); const close=button(t('close'),()=>dialog.close());
      const img=node('img');img.src=imageUrl(id,photo.id);img.alt=photo.fileName;
      img.onerror=()=>{img.replaceWith(node('p',t('imageError')));};
      dialog.append(close,img);root.append(dialog);dialog.onclose=()=>dialog.remove();dialog.showModal();
    }
    async function gallery(id,seq,grid,status,before) {
      status.replaceChildren(node('p',t('imageLoading')));
      try {
        const data=await call('photo_list',{session_id:id,before});if(seq!==request || selected!==id)return;
        data.items.forEach(photo=>{
          const card=button('',()=>viewer(id,photo),'rfid-report-photo');
          const img=node('img');img.loading='lazy';img.src=imageUrl(id,photo.id,true);img.alt=photo.fileName;
          img.onerror=()=>{img.replaceWith(node('span',t('imageFailed')));};
          card.append(img,node('span',photo.fileName));grid.append(card);
        });
        status.replaceChildren();if(!grid.children.length)status.append(node('p',t('imageEmpty')));
        if(data.nextCursor)status.append(button(t('imageMore'),()=>gallery(id,seq,grid,status,data.nextCursor)));
      } catch {if(seq===request)error(status,()=>gallery(id,seq,grid,status,before));}
    }
    filters.onsubmit=event=>{event.preventDefault();overview(1);};
    for(const key of ['from_date','to_date','company','device','status'])fields[key].addEventListener('change',refreshOptions);
    refreshOptions();
    overview();
  }
  window.RfidDeskReport={mount};
})();
