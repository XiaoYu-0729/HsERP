/*
 * ERP 报表皮肤脚本
 * ---------------------------------------------------------------------------
 * 1) 工具栏：搜索框 → 搜索 → 新建报表 → 导入报表 → 导出报表 →（勾选后）批量移动 / 批量删除
 *    - 积木把「搜索报表名称」放在左侧栏，这里搬进工具栏：原输入框隐藏，
 *      注入新输入框 +「搜索」按钮，写入根实例 `searchText` 后调用 `enterSearchClick()`。
 *    - 「新建报表」是绝对定位卡片，搜索框也绝对定位在同一行，位置全部实测写入 CSS 变量。
 *
 * 2) 目录（积木里叫「分类」，界面上统一显示为「目录」）
 *    - 顶部：目录搜索 +「添加目录」（默认新增一级目录）；
 *    - 每行右侧：`+` 新增子目录、`✕` 删除目录；有子目录时额外显示 `▸/▾` 展开/收起；
 *    - 所有目录默认收缩：不主动展开任何节点，`▸` 只是替用户点积木自己的箭头
 *      （懒加载、选中态、报表过滤全走积木原逻辑，不复制一份状态）；
 *    - 删除前先查 `/api/report/dirs/` 的统计：**目录下有报表就不让删**（避免报表变孤儿），
 *      有子目录则明确提示「同时删除 N 个子目录」并要求二次确认。
 *
 * 3) 租户隔离
 *    - 目录列表由积木 saas 拦截器按 `tenant_id` 过滤；但按 id 的读取/编辑/删除它不判归属。
 *      Spring 的 `CategoryTenantGuardFilter` + Django 的 `ownership._check_directories`
 *      双层拦截跨企业访问（实测他企业 403）；
 *    - 本脚本只渲染服务端已过滤的结果，统计接口 `/api/report/dirs/` 的企业编号
 *      只从登录态取，不接受前端传参。
 *
 * 4) 导出：不维护第二套选中状态，直接读 `selectJimureportData`（与批量删除同源）。
 *
 * 为什么不改积木组件：jar 里的改不了；插 DOM 在现有皮肤机制内做，每次 DOM 变化重新同步。
 */
(function () {
  'use strict';

  if (window.__erpReportSkinLoaded) return;
  window.__erpReportSkinLoaded = true;

  var VAR = '--erp-new-report-left';
  var OFFSET = '--erp-toolbar-offset';
  var SEARCH_LEFT = '--erp-search-left';
  var SEARCH_TOP = '--erp-search-top';
  var GAP = 8;

  var SEARCH_ID = 'erpReportSearch';
  var DIR_HEAD_ID = 'erpDirHead';
  var BTN_ID = 'erpExportReportBtn';
  var EXPORT_API = '/api/report/reports/';
  var DIR_API = '/api/report/dirs/';

  /** 目录统计：id → {name, childCount, descendantDirs, descendantReports, depth} */
  var dirStats = {};
  /** 目录搜索词（树重渲染后要重新套用） */
  var dirQuery = '';
  /**
   * 显式记录「用户主动展开过」的目录 id。
   *
   * 不依赖积木自己的展开状态：它新增子目录后会自动展开父节点、重渲染后状态也会丢，
   * 靠「点箭头」去纠正会来回打架。这里改成**自己决定显隐**（ul 的 display），
   * 默认集合为空 = 所有目录收起，语义确定。
   */
  var expandedIds = {};
  /** li → 目录节点（行内按钮靠它拿 id，避免用标题猜） */
  var rowNodes = [];
  /** 添加/编辑弹窗的观察器计时器 */
  var modalTimer = null;
  /** 本次弹窗操作的类型：{mode:'add'|'edit', parentId}（积木自己触发的编辑为空） */
  var pendingMutation = null;

  function pane() {
    return document.querySelector('.jimu-tab.ivu-tabs-tabpane');
  }

  function appVm() {
    var el = document.querySelector('#app');
    return el && el.__vue__ ? el.__vue__ : null;
  }

  /** 深度查找持有某个方法的组件实例（目录树是子组件） */
  function findVm(predicate) {
    var root = appVm();
    if (!root) return null;
    var stack = [root];
    var guard = 0;
    while (stack.length && guard < 4000) {
      guard += 1;
      var vm = stack.pop();
      if (!vm) continue;
      if (predicate(vm)) return vm;
      var kids = vm.$children || [];
      for (var i = 0; i < kids.length; i += 1) stack.push(kids[i]);
    }
    return null;
  }

  function treeVm() {
    return findVm(function (v) {
      return typeof v.handleCategoryClick === 'function' && Array.isArray(v.categoryData);
    });
  }

  function accessToken() {
    try {
      return sessionStorage.getItem('erp_access_token') || '';
    } catch (err) {
      return '';
    }
  }

  /* ---------------------------------------------------------------- 布局测量 */

  function place() {
    var box = pane();
    if (!box) return false;
    var bar = box.querySelector('.jm-toolbar');
    var card = box.querySelector('.excel-list-add');
    if (!bar || !card) return false;
    var b = bar.getBoundingClientRect();
    var p = box.getBoundingClientRect();
    if (!b.width || !p.width) return false;

    var rowLeft = Math.round(b.left - p.left);
    var rowTop = Math.round(b.top - p.top);
    box.style.setProperty(SEARCH_LEFT, rowLeft + 'px');
    box.style.setProperty(SEARCH_TOP, rowTop + 'px');

    var wrap = document.getElementById(SEARCH_ID);
    var searchWidth = wrap ? Math.round(wrap.getBoundingClientRect().width) : 0;

    var cardLeft = rowLeft + (searchWidth ? searchWidth + GAP : 0);
    box.style.setProperty(VAR, cardLeft + 'px');

    var c = card.getBoundingClientRect();
    if (c.width) {
      box.style.setProperty(
        OFFSET,
        (searchWidth ? searchWidth + GAP : 0) + c.width + GAP + 'px'
      );
    }
    return true;
  }

  /* ------------------------------------------------------- 报表搜索（工具栏） */

  function runReportSearch() {
    var vm = appVm();
    var input = document.querySelector('#' + SEARCH_ID + ' .erp-report-search-input');
    if (!vm || !input) return;
    var keyword = (input.value || '').trim();
    vm.searchText = keyword;
    if (!keyword && typeof vm.searchReportNameChange === 'function') {
      // 空值：enterSearchClick 会直接 return，必须走 on-change 那条「恢复上一个选中」的路径
      vm.searchReportNameChange({ target: { value: '' } });
      return;
    }
    if (typeof vm.enterSearchClick === 'function') {
      vm.enterSearchClick();
      return;
    }
    var original = document.querySelector('.search-report-name input');
    if (original) {
      var set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      set.call(original, keyword);
      original.dispatchEvent(new Event('input', { bubbles: true }));
      original.dispatchEvent(
        new KeyboardEvent('keyup', { key: 'Enter', keyCode: 13, bubbles: true })
      );
    }
  }

  function ensureSearch(box) {
    var bar = box.querySelector('.jm-toolbar');
    if (!bar) return;
    var wrap = document.getElementById(SEARCH_ID);
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.id = SEARCH_ID;
      wrap.className = 'erp-report-search';
      wrap.innerHTML =
        '<input type="text" class="erp-report-search-input" placeholder="搜索报表名称" autocomplete="off">' +
        '<button type="button" class="erp-report-search-btn">搜索</button>';
      wrap.querySelector('.erp-report-search-btn').addEventListener('click', runReportSearch);
      wrap.querySelector('.erp-report-search-input').addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          runReportSearch();
        }
      });
      var vm = appVm();
      if (vm && typeof vm.searchText === 'string') {
        wrap.querySelector('.erp-report-search-input').value = vm.searchText;
      }
    }
    if (wrap.parentNode !== box) box.appendChild(wrap);
  }

  /* -------------------------------------------------------------- 目录统计 */

  /**
   * 拉目录统计。
   *
   * 带**请求序号**：这个接口会在启动、每次增删改、看门狗兜底时被并发调用，
   * 如果先发的那次后返回，会用旧结果覆盖新结果（表现为「刚建的目录统计不到」），
   * 所以只接受最后一次发出的请求的结果。
   */
  var statsSeq = 0;

  function refreshDirStats() {
    var seq = (statsSeq += 1);
    return fetch(DIR_API, {
      headers: { Authorization: 'Bearer ' + accessToken() },
      credentials: 'same-origin',
      cache: 'no-store',
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (body) {
        var list = (body && body.data && body.data.list) || [];
        var map = {};
        list.forEach(function (item) {
          map[String(item.id)] = item;
        });
        if (seq === statsSeq) dirStats = map;
        return dirStats;
      })
      .catch(function () {
        return dirStats;
      });
  }

  /**
   * 确保这些目录的统计已经在手里（没有就按需补拉，最多重试 3 次）。
   *
   * 用于「刚建完目录就点删除」这种时序：统计接口比目录树慢，以前直接用
   * `statOf(id)` 判空就提示「目录信息还没加载完」，用户必须手动刷新才能继续。
   */
  function ensureStats(ids) {
    var want = ids.filter(function (id) {
      return !statOf(id);
    });
    if (!want.length) return Promise.resolve(dirStats);
    return refreshDirStats()
      .then(function () {
        return sleep(260);
      })
      .then(function () {
        return refreshDirStats();
      })
      .then(function () {
        return sleep(520);
      })
      .then(function () {
        return refreshDirStats();
      });
  }

  /* ---------------------------------------------------------------- 目录树 */

  function directChild(el, tag) {
    for (var i = 0; i < el.children.length; i += 1) {
      if (el.children[i].tagName === tag) return el.children[i];
    }
    return null;
  }

  /**
   * 一个节点下所有**直接子级 ul**。
   *
   * 注意：积木的树在根节点下会渲染多个 `ul.ivu-tree-children`（每个一级目录一组），
   * 只取 `querySelector('ul')` 会漏掉后面的目录——行按钮缺失、展开无效都是这个原因。
   */
  function childUls(li) {
    var out = [];
    for (var i = 0; i < li.children.length; i += 1) {
      if (li.children[i].tagName === 'UL') out.push(li.children[i]);
    }
    return out;
  }

  /** 一个节点下所有直接子行（跨多个 ul 展开，顺序即 DOM 顺序） */
  function childLis(li) {
    var out = [];
    childUls(li).forEach(function (ul) {
      for (var i = 0; i < ul.children.length; i += 1) {
        if (ul.children[i].tagName === 'LI') out.push(ul.children[i]);
      }
    });
    return out;
  }

  function titleOf(li) {
    var title = directChild(li, 'SPAN');
    // 标题 span 的类名里带 ivu-tree-title；直接取第一个符合的
    var spans = li.children;
    for (var i = 0; i < spans.length; i += 1) {
      if (spans[i].classList && spans[i].classList.contains('ivu-tree-title')) return spans[i];
    }
    return title && title.classList && title.classList.contains('ivu-tree-title') ? title : null;
  }

  function labelOf(li) {
    var title = titleOf(li);
    if (!title) return '';
    // 用 textContent 而不是 innerText：节点被收起（display:none）时 innerText 是空串，
    // 会导致「隐藏的目录找不到标题 → 搜索/对齐失效」。
    var inner = title.querySelector('[title]');
    return ((inner && inner.getAttribute('title')) || title.textContent || '').trim();
  }

  /**
   * 把渲染出来的 `li` 和 Vue 的 `categoryData` 对齐。
   *
   * 只按「同一层的顺序」配对，不靠标题猜 id（标题可能重名）；
   * 一旦标题对不上就跳过该行——宁可不放按钮，也不能把按钮挂到错误的目录上。
   */
  function mapRows() {
    var vm = treeVm();
    var cat = document.querySelector('.category');
    rowNodes = [];
    if (!vm || !cat) return [];
    var ul = cat.querySelector('.ivu-tree > ul.ivu-tree-children');
    if (!ul) return [];
    var domRoots = [].slice.call(ul.children).filter(function (el) {
      return el.tagName === 'LI';
    });
    var pairs = [];

    function walk(nodes, lis) {
      var count = Math.min(nodes.length, lis.length);
      for (var i = 0; i < count; i += 1) {
        var node = nodes[i];
        var li = lis[i];
        if (!node || !li) continue;
        var isRoot = String(node.id) === '0';
        if (!isRoot) {
          var label = labelOf(li);
          var name = (node.title || '').trim();
          if (label && name && label !== name) continue; // 对不上就放弃这一行
        }
        pairs.push({ node: node, li: li, isRoot: isRoot });
        var kids = node.children || [];
        var domKids = childLis(li);
        if (domKids.length && kids.length) {
          walk(kids, domKids);
        }
      }
    }

    walk(vm.categoryData || [], domRoots);
    rowNodes = pairs;
    return pairs;
  }

  function statOf(id) {
    return dirStats[String(id)] || null;
  }

  function hasChildren(node) {
    var stat = statOf(node.id);
    if (stat) return (stat.childCount || 0) > 0;
    return !!(node.children && node.children.length);
  }

  /** 行内操作区：+ 新增子目录 / ✕ 删除 / ▸ 展开收起（仅当有子目录） */
  function ensureOps(pair) {
    var li = pair.li;
    var title = titleOf(li);
    if (!title) return;
    if (getComputedStyle(title).position === 'static') title.style.position = 'relative';

    var ops = title.querySelector('.erp-dir-ops');
    if (!ops) {
      ops = document.createElement('span');
      ops.className = 'erp-dir-ops';
      title.appendChild(ops);
    }
    // 用我们自己的 ▸ 代替积木的箭头：两个控件同时存在会出现「点箭头和点按钮状态不一致」
    if (!pair.isRoot) li.classList.add('erp-has-ops');
    // 根节点只是「全部报表」的入口，不是真实目录：不放删除按钮
    var showToggle = !pair.isRoot && hasChildren(pair.node);
    var sig = (pair.isRoot ? 'root' : 'dir') + (showToggle ? '|t' : '');
    if (ops.dataset.sig === sig) {
      // 只要同步一下展开图标
      if (showToggle) syncToggleIcon(ops, li);
      return;
    }
    ops.dataset.sig = sig;
    ops.innerHTML =
      (pair.isRoot ? '' : '<button type="button" class="erp-dir-op" data-act="add" title="新增子目录">' +
        '<i class="ivu-icon ivu-icon-md-add"></i></button>') +
      (pair.isRoot ? '' : '<button type="button" class="erp-dir-op is-del" data-act="del" title="删除目录">' +
        '<i class="ivu-icon ivu-icon-md-trash"></i></button>') +
      (showToggle ? '<button type="button" class="erp-dir-op is-toggle" data-act="toggle" title="展开子目录">' +
        '<i class="ivu-icon ivu-icon-ios-arrow-forward"></i></button>' : '');
    if (showToggle) syncToggleIcon(ops, li);
  }

  function syncToggleIcon(ops, li) {
    var btn = ops.querySelector('[data-act="toggle"]');
    if (!btn) return;
    var title = btn.closest('.ivu-tree-title');
    var row = title ? title.parentElement : li;
    var open = !!expandedIds[row.dataset.erpDirId || ''];
    if (open) btn.classList.add('is-open');
    else btn.classList.remove('is-open');
    btn.title = open ? '收起子目录' : '展开子目录';
  }

  function folderArrow(li) {
    var spans = li.children;
    for (var i = 0; i < spans.length; i += 1) {
      if (spans[i].classList && spans[i].classList.contains('ivu-tree-arrow')) return spans[i];
    }
    return null;
  }

  /* ---------------------------------------------------------- 目录增删操作 */

  /** 顶部消息容器：多条提示纵向堆叠，互不覆盖 */
  function toastStack() {
    var stack = document.getElementById('erpToastStack');
    if (!stack) {
      stack = document.createElement('div');
      stack.id = 'erpToastStack';
      stack.className = 'erp-toast-stack';
      document.body.appendChild(stack);
    }
    return stack;
  }

  /**
   * 顶部提示（视口顶部居中）。
   *
   * 不放底部：操作入口都在上方（工具栏 + 目录面板），底部提示离操作点太远、
   * 而且报表列表本身会滚动，提示容易被忽略。
   * 积木自己的消息条（`.ivu-message`，top:24px）同时在场时整体下移，避免两条叠在一起。
   */
  function toast(message) {
    var stack = toastStack();
    var tip = document.createElement('div');
    tip.className = 'erp-export-toast';
    tip.textContent = message;
    stack.appendChild(tip);
    placeToastStack(stack);
    setTimeout(function () {
      if (tip.parentNode) tip.parentNode.removeChild(tip);
      if (!stack.children.length && stack.parentNode) stack.parentNode.removeChild(stack);
    }, 3800);
  }

  function placeToastStack(stack) {
    var top = 16;
    var bars = document.querySelectorAll('.ivu-message, .ivu-message-notice');
    for (var i = 0; i < bars.length; i += 1) {
      var rect = bars[i].getBoundingClientRect();
      if (rect.height > 0 && rect.bottom > 0 && rect.top < 240) {
        top = Math.max(top, Math.round(rect.bottom + 10));
      }
    }
    stack.style.top = top + 'px';
  }

  /** 打开积木自己的「新增」弹窗；parentId 为空 = 一级目录 */
  function openAddDialog(parentNode) {
    var vm = treeVm();
    if (!vm) {
      toast('页面还在加载，请稍后再试');
      return;
    }
    var data = { id: '0', title: '目录' };
    if (parentNode && String(parentNode.id) !== '0') {
      data = { id: parentNode.id, title: parentNode.title };
    }
    // 记下这次变更的类型与父级：弹窗关闭后据此补统计、补按钮、展开新建节点所在的父级
    pendingMutation = { mode: 'add', parentId: String(data.id) };
    vm.handleCategoryClick(data, 'add');
    watchDialogClosed();
  }

  /**
   * 当前打开的弹窗容器（没有则返回 null）。
   *
   * 坑：积木把 5 个弹窗都预先渲染在 DOM 里，关闭状态是靠 `ivu-modal-hidden` 类隐藏的，
   * **没有内联 display:none**。之前用 `querySelector('.ivu-modal-wrap').style.display !== 'none'`
   * 判断，永远为 true（拿到的是第一个、恰好也是隐藏的那个），于是「弹窗关闭」永远检测不到，
   * 新建目录后不会刷新统计 → 必须手动刷新页面。这里改成类名 + 计算样式双重判断。
   */
  function openModalWrap() {
    var wraps = document.querySelectorAll('.ivu-modal-wrap');
    for (var i = 0; i < wraps.length; i += 1) {
      var wrap = wraps[i];
      if (wrap.classList.contains('ivu-modal-hidden')) continue;
      if (getComputedStyle(wrap).display === 'none') continue;
      return wrap;
    }
    return null;
  }

  /** 等弹窗关闭后刷新统计与树（新增/编辑都可能改变层级） */
  function watchDialogClosed() {
    if (modalTimer) return;
    var started = Date.now();
    var wrap = null;
    modalTimer = setInterval(function () {
      if (!wrap) {
        wrap = openModalWrap();
        if (!wrap) {
          // 还没弹出来：等（最多 3 秒，避免用户没点开就一直占着计时器）
          if (Date.now() - started > 3000) {
            clearInterval(modalTimer);
            modalTimer = null;
            pendingMutation = null;
          }
          return;
        }
      }
      var closed = !document.contains(wrap) || wrap.classList.contains('ivu-modal-hidden');
      if (closed) {
        clearInterval(modalTimer);
        modalTimer = null;
        var mutation = pendingMutation;
        pendingMutation = null;
        // 弹窗关闭 = 新增/编辑已提交（取消也会走到这里，做一次无害的刷新）
        afterMutation(mutation || { mode: 'edit' });
        return;
      }
      if (Date.now() - started > 120000) {
        clearInterval(modalTimer);
        modalTimer = null;
        pendingMutation = null;
      }
    }, 300);
  }

  /* ------------------------------------------- 目录变更后的自动同步（增/改/删） */

  /** 目录树上（Vue 数据 + 已渲染行）真实存在的目录 id，不掺统计接口的结果 */
  function treeOnlyIds() {
    var ids = {};
    var vm = treeVm();
    var collect = function (nodes) {
      (nodes || []).forEach(function (node) {
        if (!node) return;
        var id = String(node.id || '');
        if (id && id !== '0') ids[id] = true;
        collect(node.children);
      });
    };
    if (vm) collect(vm.categoryData);
    // 兜底：已经渲染出来的行（即使数据还没挂上）
    rowNodes.forEach(function (pair) {
      var id = String(pair.node.id || '');
      if (id && id !== '0') ids[id] = true;
    });
    return ids;
  }

  /**
   * 目录新增 / 编辑 / 删除后的统一收尾。
   *
   * 顺序是关键（之前「建完目录马上点删除」会提示「目录信息还没加载完」，就是顺序错了）：
   *   1. 等一拍，让积木的写请求在后端提交完；
   *   2. 先拉 `/api/report/dirs/` 统计（删除保护、行内展开箭头都依赖它）；
   *   3. 等目录树把积木自己那次更新渲染完（子目录是懒加载时点一次父级箭头）；
   *   4. 再补一次统计（防止第 2 步早于提交落库），同步展开态、行内按钮与前置校验。
   *
   * **不调 `loadTreeRoot()`**：它只重载第一层，把已经加载出来的子级全丢掉
   * （实测「添加子目录」后新节点会瞬间消失）。积木自己的成功回调已经更新了树，
   * 我们只需要在它渲染完之后补统计、补按钮、把新建节点的父级展开。
   */
  function afterMutation(options) {
    var opts = options || {};
    var mode = opts.mode || 'edit';
    var parentId = opts.parentId ? String(opts.parentId) : '';

    return sleep(160)
      .then(function () {
        return refreshDirStats();
      })
      .then(function () {
        // 先把本地状态摆正，再等 DOM 重渲染——这样第一帧就能看到正确结果
        if (mode === 'delete' && opts.deletedId) {
          delete expandedIds[String(opts.deletedId)];
          pruneDirNode(String(opts.deletedId));
          return;
        }
        // 新增子目录：新节点默认是收起的，先把父级标成展开，否则刚建的目录看不见
        if (mode === 'add' && parentId && parentId !== '0') expandedIds[parentId] = true;
      })
      .then(function () {
        return waitTreeSettled(mode === 'add', parentId);
      })
      .then(function () {
        return refreshDirStats();
      })
      .then(function () {
        syncTree();
        hookActionGates();
      })
      .catch(function () {
        syncTree();
        hookActionGates();
      });
  }

  /**
   * 从目录树数据里摘掉一个节点。
   *
   * 删除是我们直接调 `$http.del` 完成的，积木的组件不知道，它自己的树不会更新；
   * 而 `loadTreeRoot()` 只重载第一层、会把已加载的子级全丢掉。所以直接改 `categoryData`
   * （splice 会触发 Vue 重渲染），其余节点和展开状态都不受影响。
   */
  function pruneDirNode(id) {
    var vm = treeVm();
    if (!vm || !Array.isArray(vm.categoryData)) return false;
    var prune = function (nodes) {
      for (var i = 0; i < nodes.length; i += 1) {
        if (String(nodes[i].id) === id) {
          nodes.splice(i, 1);
          return true;
        }
        if (nodes[i].children && prune(nodes[i].children)) return true;
      }
      return false;
    };
    return prune(vm.categoryData);
  }

  /** 目录树的行文本快照：用来判断「重渲染已经结束」（连续两拍不变即认为稳定） */
  function domTreeSignature() {
    var cat = document.querySelector('.category');
    if (!cat) return '';
    var titles = cat.querySelectorAll('.ivu-tree-title');
    var parts = [];
    for (var i = 0; i < titles.length; i += 1) {
      parts.push((titles[i].textContent || '').trim());
    }
    return parts.join('|');
  }

  /**
   * 等目录树渲染稳定。
   *
   * 积木收到写请求的成功回调后自己会更新树，Vue 还要几帧才出 DOM，行内按钮也挂在这批新行上；
   * 用「行文本快照连续两拍不变」判断，比猜时间可靠（与目录数量、层级无关）。
   */
  function waitTreeSettled(expectNew, parentId) {
    return new Promise(function (resolve) {
      var started = Date.now();
      var lastSig = null;
      var stable = 0;
      var kicked = false;
      var timer = setInterval(function () {
        var sig = domTreeSignature();
        if (sig === lastSig) stable += 1;
        else {
          stable = 0;
          lastSig = sig;
          // 树一变就立刻同步一次：展开态/行内按钮不用等最后那一次 syncTree
          syncTree();
        }
        var elapsed = Date.now() - started;
        // 新加的子目录可能是懒加载：父节点还没有子行时，点一次箭头让它把子级拉下来
        if (expectNew && !kicked && elapsed > 600 && parentId && parentId !== '0') {
          mapRows(); // 重新对齐行映射（必要时才做，避免每拍都遍历组件树）
          var parentLi = liOfDirId(parentId);
          if (parentLi && !childLis(parentLi).length) {
            kicked = true;
            var arrow = folderArrow(parentLi);
            if (arrow) arrow.click();
          }
        }
        if (elapsed > 300 && stable >= 2) {
          clearInterval(timer);
          resolve();
          return;
        }
        if (elapsed > 2500) {
          clearInterval(timer);
          resolve();
        }
      }, 140);
    });
  }

  function liOfDirId(id) {
    var target = String(id);
    for (var i = 0; i < rowNodes.length; i += 1) {
      if (String(rowNodes[i].node.id) === target) return rowNodes[i].li;
    }
    return null;
  }

  function confirmDialog(title, html, okText, danger, onOk) {
    var mask = document.createElement('div');
    mask.className = 'erp-dir-mask';
    mask.innerHTML =
      '<div class="erp-dir-box">' +
      '  <h4>' + title + '</h4>' +
      '  <p>' + html + '</p>' +
      '  <div class="erp-dir-actions">' +
      '    <button type="button" class="erp-btn-cancel">取消</button>' +
      '    <button type="button" class="erp-btn-ok' + (danger ? ' is-danger' : '') + '">' + okText + '</button>' +
      '  </div>' +
      '</div>';
    document.body.appendChild(mask);
    mask.addEventListener('click', function (event) {
      if (event.target === mask && mask.parentNode) mask.parentNode.removeChild(mask);
    });
    mask.querySelector('.erp-btn-cancel').addEventListener('click', function () {
      if (mask.parentNode) mask.parentNode.removeChild(mask);
    });
    mask.querySelector('.erp-btn-ok').addEventListener('click', function () {
      if (mask.parentNode) mask.parentNode.removeChild(mask);
      onOk();
    });
  }

  /** 删除目录：先做关联校验（有报表就拦），再二次确认，最后调积木删除接口 */
  function removeDir(node) {
    var id = String(node.id);
    var name = (node.title || '').trim() || '该目录';
    // 统计是异步结果，可能比目录树晚：先按需补拉，拿到数据再继续，不让时序把操作卡住
    ensureStats([id]).then(function () {
      var stat = statOf(id);
      var reports = stat ? stat.descendantReports || 0 : -1;
      if (reports > 0) {
        toast('目录「' + name + '」下还有 ' + reports + ' 张报表，请先把报表移到别处再删除');
        return;
      }
      var subs = stat
        ? stat.descendantDirs || 0
        : node.children
          ? node.children.length
          : 0;
      var extra = subs > 0
        ? '<span class="erp-dir-warn">该目录下还有 ' + subs + ' 个子目录，将一并删除。</span>'
        : '';
      if (reports < 0) {
        // 统计确实拿不到（极少见）：不静默删除，把风险说清楚再让用户决定
        extra +=
          '<span class="erp-dir-warn">暂时读不到该目录下的报表数量，' +
          '如果里面有报表，删除后会变成未归类。</span>';
      }
      confirmDialog(
        '删除目录',
        '确定删除目录「' + name + '」吗？删除后不可恢复。' + extra,
        '删除',
        true,
        function () {
          doDeleteDir(id);
        }
      );
    });
  }

  /**
   * 删除成功的提示「只出现一次」。
   *
   * 积木自己的成功提示（顶部）先到，就不再补；只有它确实没弹出来时（版本差异、
   * 被静音等）才由我们兜底一条，避免同一次删除出现两条「删除成功」。
   */
  function confirmDeleteQuietly() {
    var deadline = Date.now() + 900;
    var timer = setInterval(function () {
      if (hasSuccessNotice()) {
        clearInterval(timer);
        return;
      }
      if (Date.now() > deadline) {
        clearInterval(timer);
        toast('目录已删除');
      }
    }, 150);
  }

  /** 页面上是否已有「…成功」类提示（iView 的 Message / Notice） */
  function hasSuccessNotice() {
    var nodes = document.querySelectorAll('.ivu-message-notice-content, .ivu-notice-notice');
    for (var i = 0; i < nodes.length; i += 1) {
      if ((nodes[i].textContent || '').indexOf('成功') >= 0) return true;
    }
    return false;
  }

  function doDeleteDir(id) {
    // $http 是积木在 request.js 里声明的顶层常量（同一全局作用域可访问），
    // 复用它就能自动带上签名头（X-Sign / X-TIMESTAMP），不必自己算 MD5。
    if (typeof $http === 'undefined' || !$http || typeof $http.del !== 'function') {
      toast('页面未就绪，请刷新后重试');
      return;
    }
    $http.del({
      contentType: 'json',
      url: '/jmreport/category/deleteById',
      data: { id: id },
      success: function () {
        // 成功提示只出现一次：积木自己会弹（顶部「删除成功！」），脚本不再补；
        // 万一它没有弹出来，再由我们兜底提示一条。
        confirmDeleteQuietly();
        afterMutation({ mode: 'delete', deletedId: String(id) });
      },
      fail: function (res) {
        toast((res && res.message) || '删除失败');
      },
      error: function () {
        toast('删除失败，请稍后重试');
      },
    });
  }

  /* ----------------------------------------------------------- 目录搜索过滤 */

  function filterNode(li, query) {
    var label = labelOf(li).toLowerCase();
    var self = label.indexOf(query) >= 0;
    var childVisible = false;
    var kids = childLis(li);
    for (var i = 0; i < kids.length; i += 1) {
      if (filterNode(kids[i], query)) childVisible = true;
    }
    var visible = self || childVisible;
    li.style.display = visible ? '' : 'none';
    return visible;
  }

  function applyDirFilter(raw) {
    dirQuery = (raw || '').trim();
    var cat = document.querySelector('.category');
    if (!cat) return;
    var ul = cat.querySelector('.ivu-tree > ul.ivu-tree-children');
    if (!ul) return;
    var lis = [].slice.call(ul.children).filter(function (el) {
      return el.tagName === 'LI';
    });
    var query = dirQuery.toLowerCase();

    if (!query) {
      lis.forEach(function (li) {
        li.style.display = '';
      });
      updateEmptyHint();
      return;
    }
    var shown = 0;
    lis.forEach(function (li, index) {
      if (index === 0) {
        // 根节点「目录」固定显示，只统计其下命中的条目
        var childShown = 0;
        childLis(li).forEach(function (kid) {
          if (filterNode(kid, query)) childShown += 1;
        });
        li.style.display = '';
        shown += childShown;
        return;
      }
      if (filterNode(li, query)) shown += 1;
    });
    updateEmptyHint(shown === 0);
  }

  function updateEmptyHint(noMatch) {
    var cat = document.querySelector('.category');
    if (!cat) return;
    var total = Object.keys(dirStats).length;
    var show = (total === 0 && !dirQuery) || noMatch;
    var text = noMatch ? '没有匹配的目录' : '暂无目录，点击「添加目录」新建';
    var hint = document.getElementById('erpDirEmpty');
    if (!show) {
      if (hint && hint.parentNode) hint.parentNode.removeChild(hint);
      return;
    }
    if (!hint) {
      hint = document.createElement('div');
      hint.id = 'erpDirEmpty';
      hint.className = 'erp-dir-empty';
      cat.appendChild(hint);
    }
    hint.textContent = text;
  }

  /* --------------------------------------------------------- 文案统一（目录） */

  /** 积木自带文案里的「文件夹」统一显示为「目录」（只改系统文案，不动用户起的名字） */
  function translateTerms() {
    var vm = treeVm();
    if (vm && Array.isArray(vm.categoryData)) {
      vm.categoryData.forEach(function (node) {
        if (String(node.id) === '0' && node.title === '文件夹') {
          vm.$set(node, 'title', '目录');
        }
      });
    }

    var scopes = document.querySelectorAll(
      '.ivu-layout-sider, .ivu-modal-wrap, .ivu-modal-confirm, .ivu-message, .ivu-tooltip-inner'
    );
    for (var s = 0; s < scopes.length; s += 1) {
      replaceInScope(scopes[s]);
    }
  }

  function replaceInScope(scope) {
    if (!scope) return;
    var walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, null);
    var targets = [];
    while (walker.nextNode()) targets.push(walker.currentNode);
    targets.forEach(function (node) {
      var value = node.nodeValue;
      if (!value || value.indexOf('文件夹') < 0) return;
      var parent = node.parentElement;
      if (parent && parent.closest('.ivu-tree-title')) {
        // 目录名是用户数据：只有恰好是系统虚拟根节点时才替换
        if (value.trim() === '文件夹') node.nodeValue = '目录';
        return;
      }
      node.nodeValue = value.split('文件夹').join('目录');
    });

    var withAttrs = scope.querySelectorAll('[placeholder], [title]');
    for (var i = 0; i < withAttrs.length; i += 1) {
      var el = withAttrs[i];
      ['placeholder', 'title'].forEach(function (attr) {
        var value = el.getAttribute(attr);
        if (!value || value.indexOf('文件夹') < 0) return;
        if (el.closest('.ivu-tree-title')) {
          if (value.trim() === '文件夹') el.setAttribute(attr, '目录');
          return;
        }
        el.setAttribute(attr, value.split('文件夹').join('目录'));
      });
    }
  }

  /* --------------------------------------------------------- 新建报表前置校验 */

  /**
   * 当前选中的目录 id。
   *
   * 积木把选中节点放在 `selectRowKeys`（数组），而 `selectKey` 实测一直是空串，
   * 所以这里以 `selectRowKeys[0].id` 为准，`selectKey` 只作为兜底。
   * 未选中任何目录时会回落成虚拟根 `'0'`。
   */
  function selectedDirId() {
    var vm = treeVm();
    if (!vm) return '';
    var rows = Array.isArray(vm.selectRowKeys) ? vm.selectRowKeys : [];
    var id = rows.length ? String(rows[0].id || '') : '';
    if (!id && vm.selectKey) id = String(vm.selectKey);
    return id.trim();
  }

  /**
   * 当前页面已知的目录 id 集合。
   *
   * **不只看 `dirStats`**：它是 `/api/report/dirs/` 的异步结果，比目录树晚一步。
   * 新建目录后用户往往立刻点「新建报表」，那时请求还没回来，只看统计就会误报“没有目录”。
   * 所以这里以**目录树本身**为准（Vue 的 `categoryData` + 已渲染的行），统计只做补充：
   * 树一渲染出来，判断就是同步准确的。
   */
  function treeDirIds() {
    var ids = treeOnlyIds();
    for (var key in dirStats) ids[key] = true;
    return ids;
  }

  /** 是否存在自定义目录 */
  function hasCustomDir() {
    for (var key in treeDirIds()) {
      if (key) return true;
    }
    return false;
  }

  /** 选中的是否是一个真实存在的自定义目录（根节点 '0' 不算） */
  function isCustomDirSelected() {
    var id = selectedDirId();
    if (!id || id === '0') return false;
    return !!treeDirIds()[id];
  }

  /** 按 id 找树里的节点（统计还没回来时用它判断有没有子级） */
  function nodeById(id) {
    var vm = treeVm();
    var target = String(id);
    var found = null;
    var walk = function (nodes) {
      (nodes || []).forEach(function (node) {
        if (found || !node) return;
        if (String(node.id) === target) {
          found = node;
          return;
        }
        walk(node.children);
      });
    };
    if (vm) walk(vm.categoryData);
    return found;
  }

  /** 选中的目录是否**没有子目录**（只有末级目录能存报表） */
  function isLeafDirSelected() {
    var id = selectedDirId();
    if (!id || id === '0') return false;
    return !dirHasChildren(id);
  }

  /** 目录不满足时返回提示文案；满足返回空串（供按钮 tooltip 与点击校验共用） */
  function dirGateReason() {
    if (!hasCustomDir()) return '请先创建目录';
    if (!isCustomDirSelected()) return '请选择目录';
    if (!isLeafDirSelected()) return '请选择末级目录';
    return '';
  }

  /**
   * 目录前置校验（新建报表 / 导入报表 共用）。
   *
   * 目录存在性以目录树为准，避免“刚建完目录、统计还没回来”时误判；
   * 判定用到的数据比 `dirStats` 新时，顺手在后台补一次统计（供删除保护等场景使用）。
   */
  var lastGateRefresh = 0;

  function canUseDirAction() {
    var reason = dirGateReason();
    if (reason) {
      toast(reason);
      // 判定用到了比统计更新的数据（例如刚建完目录）：后台补一次统计，2s 内不重复发
      if (Object.keys(dirStats).length !== Object.keys(treeDirIds()).length) {
        var now = Date.now();
        if (now - lastGateRefresh > 2000) {
          lastGateRefresh = now;
          refreshDirStats().then(function () {
            hookActionGates();
          });
        }
      }
      return false;
    }
    return true;
  }

  /** 给按钮挂一行悬浮说明（保留原 title，恢复时还原） */
  function syncGateHint(el, reason) {
    if (!el) return;
    if (el.dataset.erpOrigTitle === undefined) {
      el.dataset.erpOrigTitle = el.getAttribute('title') || '';
    }
    el.title = reason || el.dataset.erpOrigTitle || '';
  }

  /**
   * 给「新建报表」卡片和「导入报表」按钮加同一道前置校验。
   *
   * 都在**捕获阶段**拦：校验不过就 stopImmediatePropagation，
   * 新建下拉不会展开、导入的文件选择框也不会弹出；通过则完全放行原逻辑。
   */
  function bindDirGate(el) {
    if (!el) return;
    if (el.dataset.erpDirGate !== '1') {
      el.dataset.erpDirGate = '1';
      el.addEventListener(
        'click',
        function (event) {
          if (canUseDirAction()) return;
          event.preventDefault();
          event.stopPropagation();
          event.stopImmediatePropagation();
        },
        true
      );
    }
  }

  function findImportButton() {
    var bar = document.querySelector('.jm-toolbar');
    if (!bar) return null;
    var buttons = [].slice.call(bar.querySelectorAll('button'));
    for (var i = 0; i < buttons.length; i += 1) {
      if ((buttons[i].innerText || '').replace(/\s+/g, '') === '导入报表') return buttons[i];
    }
    return null;
  }

  function hookActionGates() {
    var card = document.querySelector('.excel-list-add');
    var importBtn = findImportButton();
    bindDirGate(card);
    bindDirGate(importBtn);
    var reason = dirGateReason();
    syncGateHint(card, reason);
    syncGateHint(importBtn, reason);
  }

  /* ------------------------------------------------------------- 目录面板头 */

  function ensureDirHead() {
    var cat = document.querySelector('.category');
    if (!cat || !cat.parentNode) return;
    if (!cat.classList.contains('erp-dir-panel')) cat.classList.add('erp-dir-panel');

    var head = document.getElementById(DIR_HEAD_ID);
    if (!head) {
      head = document.createElement('div');
      head.id = DIR_HEAD_ID;
      head.className = 'erp-dir-head';
      head.innerHTML =
        '<input type="text" class="erp-dir-search" placeholder="搜索目录" autocomplete="off">' +
        '<button type="button" class="erp-dir-add">添加目录</button>';
      head.querySelector('.erp-dir-search').addEventListener('input', function () {
        applyDirFilter(this.value);
      });
      head.querySelector('.erp-dir-add').addEventListener('click', function () {
        openAddDialog(null);
      });
      // 行内按钮统一走事件委托：行是积木渲染的，逐个绑定会随重渲染丢失
      cat.addEventListener('click', onTreeClick, true);
      // 有子目录的节点不允许被选中（只展开/收起）
      bindTreeSelectGuard(cat);
    }
    if (head.nextElementSibling !== cat) cat.parentNode.insertBefore(head, cat);
  }

  function onTreeClick(event) {
    var btn = event.target && event.target.closest ? event.target.closest('.erp-dir-op') : null;
    if (!btn) return;
    event.preventDefault();
    event.stopPropagation();
    var title = btn.closest('.ivu-tree-title');
    var li = title ? title.parentElement : null;
    if (!li) return;
    var pair = null;
    for (var i = 0; i < rowNodes.length; i += 1) {
      if (rowNodes[i].li === li) {
        pair = rowNodes[i];
        break;
      }
    }
    if (!pair) return;
    var act = btn.getAttribute('data-act');
    if (act === 'add') openAddDialog(pair.node);
    else if (act === 'del') removeDir(pair.node);
    else if (act === 'toggle') toggleDir(pair);
  }

  /**
   * 展开 / 收起一个目录。
   *
   * 以**当前 DOM 是否可见**为准来切换，而不是只看 `expandedIds`：
   * 积木自己的 `expand` 状态会在重渲染时把 `ul` 的 `display` 改回去，
   * 只按自己的标记判断会出现「明明没展开，点一下却变成收起」的空点击。
   */
  function toggleDir(pair) {
    var li = pair.li;
    var id = String(pair.node.id);
    var uls = childUls(li);
    var isOpen = false;
    for (var i = 0; i < uls.length; i += 1) {
      if (getComputedStyle(uls[i]).display !== 'none') {
        isOpen = true;
        break;
      }
    }

    if (isOpen) {
      delete expandedIds[id];
      uls.forEach(function (u) {
        u.style.display = 'none';
      });
      var icon = titleOf(li) ? titleOf(li).querySelector('.erp-dir-ops') : null;
      if (icon) syncToggleIcon(icon, li);
      return;
    }

    expandedIds[id] = true;
    if (uls.length) {
      uls.forEach(function (u) {
        u.style.display = '';
      });
      var icon2 = titleOf(li) ? titleOf(li).querySelector('.erp-dir-ops') : null;
      if (icon2) syncToggleIcon(icon2, li);
      return;
    }
    // 子级还没加载过：点积木的箭头触发懒加载，加载完再展开
    var arrow = folderArrow(li);
    if (arrow) arrow.click();
    setTimeout(function () {
      childUls(li).forEach(function (u) {
        u.style.display = '';
      });
      syncTree();
    }, 420);
  }

  function pairOfLi(li) {
    for (var i = 0; i < rowNodes.length; i += 1) {
      if (rowNodes[i].li === li) return rowNodes[i];
    }
    return null;
  }

  function syncTree() {
    var pairs = mapRows();
    for (var i = 0; i < pairs.length; i += 1) {
      ensureOps(pairs[i]);
      applyExpanded(pairs[i]);
      applyLeafLock(pairs[i]);
    }
    hideRootRow();
    stretchTree();
    updateEmptyHint();
    resyncIfChanged();
  }

  /* --------------------------------------- 末级目录（唯一能存报表的目录） */

  /**
   * 目录是否还有子目录。
   *
   * 以 `/api/report/dirs/` 的 `childCount` 为准（它就是库里 `parent_id = id` 的条数）；
   * 统计还没覆盖到（请求在途 / 失败）时退到目录树数据看 `children`，
   * 都判断不了就按「末级」处理 —— 后端保存时会用同一个口径再判一次
   * （`apps/report/ownership.py::_check_leaf_target`），不会真的写进父目录。
   */
  function dirHasChildren(id) {
    var stat = statOf(id);
    if (stat) return (stat.childCount || 0) > 0;
    var node = nodeById(id);
    if (node) return !!(node.children && node.children.length);
    return false;
  }

  /** 有子目录的行置灰（仍然可以展开/收起、可以加子目录、可以删除） */
  function applyLeafLock(pair) {
    var title = titleOf(pair.li);
    if (!title) return;
    var locked = !pair.isRoot && hasChildren(pair.node);
    if (locked === title.classList.contains('erp-dir-locked')) return;
    title.classList.toggle('erp-dir-locked', locked);
  }

  /**
   * 左侧目录树的**选中拦截**：有子目录的节点不能被选中。
   *
   * 场景：新建报表时，当前选中的目录就是报表的落库位置（`menuItem` → `designerObj.type`）。
   * 父目录只当容器用，选它就等于把报表挂在一个还有下级的节点上，所以这里直接不让选；
   * 点它仍然会展开/收起（这是用户对文件夹的直觉操作）。
   *
   * 在**捕获阶段**拦：积木的 `on-select-change` 绑定在标题元素上，
   * 祖先先拿到事件并 stopPropagation，它就不会执行，选中态保持在上一个末级目录上。
   */
  function onTreeSelectGuard(event) {
    if (!event.target || !event.target.closest) return;
    if (event.target.closest('.erp-dir-op')) return; // 行内按钮由 onTreeClick 处理
    var title = event.target.closest('.ivu-tree-title');
    if (!title) return;
    var pair = pairOfLi(title.parentElement);
    if (!pair || pair.isRoot) return;
    if (!hasChildren(pair.node)) return; // 末级目录：正常选中，放行
    event.preventDefault();
    event.stopPropagation();
    toggleDir(pair);
  }

  function bindTreeSelectGuard(cat) {
    if (!cat || cat.dataset.erpSelectGuard === '1') return;
    cat.dataset.erpSelectGuard = '1';
    cat.addEventListener('click', onTreeSelectGuard, true);
  }

  /**
   * 目录**选择控件**（积木的 `j-tree-select-radio` / `j-move-folders`）里，
   * 把有子目录的节点置灰并禁止点击。
   *
   * 这两个控件的节点 `li` 上拿不到 id，但组件实例的 `formTreeData` 里有，
   * 而且**渲染顺序与数组顺序一致**（积木按数组逐个建节点，收起的节点不渲染子级），
   * 所以按结构逐层对齐即可，不需要猜标题（标题会被我们改写成「目录」）。
   */
  function selectorPairs(root) {
    var vm = root.__vue__;
    var tree = root.querySelector('.ivu-tree');
    var top = tree ? directChild(tree, 'UL') : null;
    if (!vm || !Array.isArray(vm.formTreeData) || !top) return [];

    // 坑：积木的树在**每个**子节点下都会单独渲染一个 `ul.ivu-tree-children`
    // （不是所有子级共用一个 ul），所以直接子行要跨多个 ul 收集；
    // 只取 `querySelector('ul')` 会漏掉除第一个之外的所有同级节点。
    var lisOf = function (li) {
      var out = [];
      for (var i = 0; i < li.children.length; i += 1) {
        if (li.children[i].tagName !== 'UL') continue;
        var ul = li.children[i];
        for (var j = 0; j < ul.children.length; j += 1) {
          if (ul.children[j].tagName === 'LI') out.push(ul.children[j]);
        }
      }
      return out;
    };
    var topLis = [];
    for (var t = 0; t < top.children.length; t += 1) {
      if (top.children[t].tagName === 'LI') topLis.push(top.children[t]);
    }

    var pairs = [];
    var walk = function (lis, nodes) {
      var count = Math.min(lis.length, (nodes || []).length);
      for (var j = 0; j < count; j += 1) {
        var node = nodes[j];
        if (!node) continue;
        pairs.push({ li: lis[j], node: node });
        if (node.children && node.children.length) {
          walk(lisOf(lis[j]), node.children);
        }
      }
    };
    walk(topLis, vm.formTreeData);
    return pairs;
  }

  /**
   * 目录**选择控件**（积木的 `j-tree-select-radio` / `j-move-folders`）的处理规则。
   *
   * 两种场景规则不同，不能一刀切：
   *
   * - `leaf`（报表的存储位置：设计器「报表信息」的所属目录、列表页「移动」报表）
   *   —— 只能选**没有子目录**的末级目录；
   * - `parent`（「新增/编辑目录」的上级目录）
   *   —— 有子目录的节点**可以**选（它本来就是容器），但**已经直接放了报表**的目录不能选，
   *      否则一个目录既装报表又装子目录，语义又乱了；
   * - 空串 = 不处理（移动**目录自身**时目标是父级，不受末级限制）。
   *
   * 两种场景都**不显示根节点**（根只是虚拟容器，不是可选的目录）。
   */
  function selectorMode(root) {
    var vm = root.__vue__;
    if (root.classList.contains('move-category-tree')) {
      return vm && vm.hiddenNodeKey ? '' : 'leaf';
    }
    var wrap = root.closest('.ivu-modal-wrap');
    if (!wrap) return '';
    var text = wrap.innerText || wrap.textContent || '';
    if (text.indexOf('报表信息') >= 0) return 'leaf';
    // 新增/编辑目录弹窗固定有「上级目录:」这一项
    if (text.indexOf('上级') >= 0) return 'parent';
    return '';
  }

  /** 目录里是否**直接**放着报表（这种目录不能再挂子目录） */
  function dirHasReports(id) {
    var stat = statOf(id);
    return !!(stat && (stat.directReports || 0) > 0);
  }

  /**
   * 隐藏选择控件里的根节点（「目录 / 文件夹」那一行），只展示自定义目录。
   *
   * 只隐藏根节点的**行**（标题 + 箭头），子级 `ul` 仍然可见 —— 直接 `display:none` 整个
   * `li` 会把整棵树一起藏掉（子级是嵌在根 li 里的）。
   * 根行藏了以后就没法点箭头展开，所以顺手把根设为展开。
   */
  function hideSelectorRoot(root, pairs) {
    var vm = root.__vue__;
    var data = vm && vm.formTreeData;
    if (Array.isArray(data) && data[0] && String(data[0].id) === '0') {
      if (!data[0].expand && typeof vm.$set === 'function') vm.$set(data[0], 'expand', true);
      // 显示值还停在根（「文件夹 / 目录」）时清成占位符，别让人以为选了根
      var shown = String(vm.showValue || '').trim();
      if (shown === '文件夹' || shown === '目录') vm.showValue = '';
    }
    for (var i = 0; i < pairs.length; i += 1) {
      if (String(pairs[i].node.id) !== '0') continue;
      if (!pairs[i].li.classList.contains('erp-select-root')) {
        pairs[i].li.classList.add('erp-select-root');
      }
    }
  }

  function guardSelectorClicks(root) {
    if (root.dataset.erpLeafGuard === '1') return;
    root.dataset.erpLeafGuard = '1';
    root.addEventListener(
      'click',
      function (event) {
        var title = event.target && event.target.closest ? event.target.closest('.ivu-tree-title') : null;
        if (!title || !title.classList.contains('erp-dir-locked')) return;
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
        toast(title.dataset.erpLockedTip || '该目录下还有子目录，请选择末级目录');
      },
      true
    );
  }

  /**
   * 让树里的高亮**只跟着输入框里的值走**。
   *
   * 积木这个控件的「选中态」有两份：`formTreeData[].selected`（决定蓝底）和
   * `showValue`（决定输入框文字）。两者会脱节，实测两种典型场景：
   *
   *   - 行内 `+` 新增子目录时，`initTreeSelected('')` 先把显示值清空，
   *     但 `setTreeData` 仍按 `initValue`（父目录 id）把父节点标成 selected
   *     → 输入框是空的，树里却有一条蓝底；
   *   - 点输入框右侧的「×」清空，只清了 `showValue`，`selected` 留在原地。
   *
   * 这里按显示值重算一遍：只有名字与显示值一致的节点保留高亮，其它一律清掉。
   */
  function syncSelectorSelection(root) {
    var vm = root.__vue__;
    if (!vm || !Array.isArray(vm.formTreeData)) return;
    var shown = String(vm.showValue || '').trim();
    var walk = function (nodes) {
      (nodes || []).forEach(function (node) {
        if (!node) return;
        var should = !!shown && String(node.title || '').trim() === shown;
        if (!!node.selected !== should && typeof vm.$set === 'function') {
          vm.$set(node, 'selected', should);
        }
        walk(node.children);
      });
    };
    walk(vm.formTreeData);
  }

  function syncSelectorLocks() {
    var roots = document.querySelectorAll('.move-category-tree, .category-tree');
    for (var i = 0; i < roots.length; i += 1) {
      var root = roots[i];
      var mode = selectorMode(root);
      if (!mode) continue;
      // 文案统一：「所属文件夹 / 上级文件夹」→「…目录」（只改系统文案，不动目录名）
      replaceInScope(root.closest('.ivu-modal-wrap') || root);
      guardSelectorClicks(root);
      var pairs = selectorPairs(root);
      hideSelectorRoot(root, pairs);
      syncSelectorSelection(root);
      for (var j = 0; j < pairs.length; j += 1) {
        var title = titleOf(pairs[j].li);
        if (!title) continue;
        var id = String(pairs[j].node.id || '');
        if (!id || id === '0') continue;
        var locked;
        var tip;
        if (mode === 'leaf') {
          locked = dirHasChildren(id);
          tip = '该目录下还有子目录，请选择末级目录';
        } else {
          locked = dirHasReports(id);
          tip = '该目录里已有报表，不能再建子目录；请选择其它目录';
        }
        title.dataset.erpLockedTip = locked ? tip : '';
        if (locked !== title.classList.contains('erp-dir-locked')) {
          title.classList.toggle('erp-dir-locked', locked);
        }
      }
    }
  }

  /** DOM 里一级目录的个数（根节点下所有直接子行） */
  function topLevelDomCount() {
    var cat = document.querySelector('.category');
    if (!cat) return 0;
    var rootUl = cat.querySelector('.ivu-tree > ul.ivu-tree-children');
    if (!rootUl) return 0;
    var rootLi = null;
    for (var i = 0; i < rootUl.children.length; i += 1) {
      if (rootUl.children[i].tagName === 'LI') {
        rootLi = rootUl.children[i];
        break;
      }
    }
    return rootLi ? childLis(rootLi).length : 0;
  }

  /** 统计里一级目录的个数 */
  function topLevelStatCount() {
    var count = 0;
    for (var key in dirStats) {
      if (!dirStats[key].parentId) count += 1;
    }
    return count;
  }

  /**
   * 兜底：界面上的目录数与本地统计不一致时，自动重拉一次统计。
   *
   * 不依赖「点的是哪个按钮」——无论新增来自我们的「添加目录」、行内 `+`，
   * 还是积木自带菜单，只要树变了就会自己收敛。带 1.5s 节流，避免抖动时刷接口。
   */
  var lastResync = 0;
  function resyncIfChanged() {
    if (!statsLoaded) return;
    if (topLevelDomCount() === topLevelStatCount()) return;
    var now = Date.now();
    if (now - lastResync < 1500) return;
    lastResync = now;
    refreshDirStats().then(function () {
      syncTree();
      hookActionGates();
    });
  }

  /**
   * 让树撑满面板宽度。
   *
   * 积木自带的样式把 `.ivu-tree` 限宽 200px，而它的 `<style>` 在文档里排得比皮肤 CSS 更靠后，
   * 同权重下会盖掉我们的规则。这里直接写**行内 !important**，与加载顺序无关。
   * 加 data 标记避免每次同步都重复写属性（那会触发 MutationObserver 自激）。
   */
  function stretchTree() {
    var cat = document.querySelector('.category');
    if (!cat) return;
    var targets = cat.querySelectorAll('.ivu-tree, .ivu-tree-children');
    for (var i = 0; i < targets.length; i += 1) {
      var el = targets[i];
      if (el.dataset.erpWide === '1') continue;
      el.style.setProperty('width', '100%', 'important');
      el.style.setProperty('box-sizing', 'border-box', 'important');
      el.dataset.erpWide = '1';
    }
  }

  /**
   * 隐藏虚拟根节点「目录」。
   *
   * 只隐藏根节点的**标题行**（和它的箭头），**不能**把整个 li 藏掉——
   * 子目录是挂在根 li 的 ul 里的，li 一隐藏，整棵目录树都会消失。
   * 同时把根下面的子层 ul 强制显示，避免根节点的折叠状态影响列表。
   */
  function hideRootRow() {
    var cat = document.querySelector('.category');
    if (!cat) return;
    var rootUl = cat.querySelector('.ivu-tree > ul.ivu-tree-children');
    if (!rootUl) return;
    var rootLi = null;
    for (var i = 0; i < rootUl.children.length; i += 1) {
      if (rootUl.children[i].tagName === 'LI') {
        rootLi = rootUl.children[i];
        break;
      }
    }
    if (!rootLi) return;
    rootLi.classList.add('erp-dir-root');
    var title = titleOf(rootLi);
    if (title) title.style.display = 'none';
    var arrow = folderArrow(rootLi);
    if (arrow) arrow.style.display = 'none';
    childUls(rootLi).forEach(function (ul) {
      ul.style.display = '';
      // 根节点隐藏后，它原本的层级缩进就没有意义了：收到 8px，
      // 让一级目录与上方「搜索目录」输入框左对齐（更靠左，也给长名字多留空间）
      ul.style.setProperty('padding-left', '8px', 'important');
    });
  }

  /** 按 expandedIds 决定子层 ul 的显隐，并把 id 记到行上供图标判断 */
  function applyExpanded(pair) {
    if (pair.isRoot) return;
    var li = pair.li;
    li.dataset.erpDirId = String(pair.node.id);
    var uls = childUls(li);
    if (!uls.length) return;
    var visible = !!expandedIds[String(pair.node.id)];
    uls.forEach(function (ul) {
      ul.style.display = visible ? '' : 'none';
    });
  }

  /* ------------------------------------------------------------ 导出按钮 */

  function selectedReports() {
    var vm = appVm();
    var list = vm && vm.selectJimureportData;
    return Array.isArray(list) ? list : [];
  }

  function importButton(box) {
    var bar = box.querySelector('.jm-toolbar');
    if (!bar) return null;
    var buttons = [].slice.call(bar.querySelectorAll('button'));
    for (var i = 0; i < buttons.length; i += 1) {
      if ((buttons[i].innerText || '').replace(/\s+/g, '').indexOf('导入报表') >= 0) {
        return buttons[i];
      }
    }
    return bar.querySelector('button') || null;
  }

  function syncEnabled() {
    var btn = document.getElementById(BTN_ID);
    if (!btn) return;
    var count = selectedReports().length;
    btn.disabled = count === 0;
    btn.className = 'erp-export-report' + (count === 0 ? ' is-disabled' : '');
    btn.title = count === 0
      ? '请先勾选要导出的报表（鼠标移到报表缩略图上会出现复选框）'
      : '导出已选的 ' + count + ' 张报表';
  }

  function ensureButton() {
    var box = pane();
    if (!box) return;
    var anchor = importButton(box);
    if (!anchor) return;

    var btn = document.getElementById(BTN_ID);
    if (!btn) {
      btn = document.createElement('button');
      btn.id = BTN_ID;
      btn.type = 'button';
      btn.className = 'erp-export-report is-disabled';
      btn.textContent = '导出报表';
      btn.disabled = true;
      btn.addEventListener('click', openDialog);
    }
    if (anchor.nextElementSibling !== btn) {
      anchor.parentNode.insertBefore(btn, anchor.nextSibling);
    }
    syncEnabled();
  }

  /* --------------------------------------------------------- 格式选择弹框 */

  function closeDialog() {
    var mask = document.querySelector('.erp-export-mask');
    if (mask && mask.parentNode) mask.parentNode.removeChild(mask);
  }

  function openDialog() {
    var list = selectedReports().slice();
    if (!list.length) return;
    if (document.querySelector('.erp-export-mask')) return;

    var mask = document.createElement('div');
    mask.className = 'erp-export-mask';
    mask.innerHTML =
      '<div class="erp-export-box">' +
      '  <h4>导出报表</h4>' +
      '  <div class="erp-export-sub">已选 <b>' + list.length + '</b> 张报表，每张导出一个文件</div>' +
      '  <label><input type="radio" name="erp-export-fmt" value="xlsx" checked> Excel 工作簿（.xlsx）</label>' +
      '  <label><input type="radio" name="erp-export-fmt" value="csv"> CSV 文本（.csv）</label>' +
      '  <div class="erp-export-actions">' +
      '    <button type="button" class="erp-btn-cancel">取消</button>' +
      '    <button type="button" class="erp-btn-ok">导出</button>' +
      '  </div>' +
      '</div>';
    document.body.appendChild(mask);

    mask.addEventListener('click', function (event) {
      if (event.target === mask) closeDialog();
    });
    mask.querySelector('.erp-btn-cancel').addEventListener('click', closeDialog);
    mask.querySelector('.erp-btn-ok').addEventListener('click', function () {
      var picked = mask.querySelector('input[name="erp-export-fmt"]:checked');
      var format = (picked && picked.value) || 'xlsx';
      closeDialog();
      runExport(list, format);
    });
    mask.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') closeDialog();
    });
  }

  /* ------------------------------------------------------------- 下载执行 */

  function filenameOf(disposition, fallback) {
    if (!disposition) return fallback;
    var star = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
    if (star && star[1]) {
      try {
        return decodeURIComponent(star[1]);
      } catch (err) {
        /* 解码失败用兜底名 */
      }
    }
    var plain = /filename="?([^";]+)"?/i.exec(disposition);
    return (plain && plain[1]) || fallback;
  }

  function saveBlob(blob, filename) {
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 10000);
  }

  function sleep(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  function runExport(list, format) {
    var failed = [];
    var chain = Promise.resolve();

    list.forEach(function (report, index) {
      chain = chain.then(function () {
        var name = report.name || '未命名报表';
        return fetch(
          EXPORT_API + encodeURIComponent(report.id) + '/export/?format=' + encodeURIComponent(format),
          { headers: { Authorization: 'Bearer ' + accessToken() }, credentials: 'same-origin' }
        )
          .then(function (response) {
            var type = response.headers.get('content-type') || '';
            if (type.indexOf('application/json') >= 0) {
              return response.json().then(function (body) {
                throw new Error((body && body.msg) || '导出失败');
              });
            }
            if (!response.ok) throw new Error('导出失败（HTTP ' + response.status + '）');
            return response.blob().then(function (blob) {
              saveBlob(
                blob,
                filenameOf(response.headers.get('content-disposition'), name + '.' + format)
              );
            });
          })
          .catch(function (err) {
            failed.push(name + '（' + ((err && err.message) || '导出失败') + '）');
          })
          .then(function () {
            return index < list.length - 1 ? sleep(350) : null;
          });
      });
    });

    chain.then(function () {
      if (!failed.length) {
        toast('已导出 ' + list.length + ' 个文件');
      } else if (failed.length === list.length) {
        toast(failed.join('；'));
      } else {
        toast('成功 ' + (list.length - failed.length) + ' 个，失败：' + failed.join('；'));
      }
    });
  }

  /* ----------------------------------------------------------------- 调度 */

  var pending = null;
  var statsLoaded = false;

  function compose() {
    var box = pane();
    if (!box) return;
    ensureSearch(box);
    place();
    ensureButton();
    ensureDirHead();
    syncTree();
    hookActionGates();
    // 目录选择控件（移动弹窗 / 设计器「报表信息」）里的非末级目录置灰
    syncSelectorLocks();
    translateTerms();
    if (dirQuery) applyDirFilter(dirQuery);
  }

  function schedule() {
    if (pending) return;
    pending = setTimeout(function () {
      pending = null;
      compose();
    }, 120);
  }

  function boot() {
    refreshDirStats().then(function () {
      statsLoaded = true;
      compose();
      syncSelectorLocks();
    });
    compose();
    var tries = 0;
    var timer = setInterval(function () {
      tries += 1;
      compose();
      if (place() || tries > 40) clearInterval(timer);
    }, 250);
  }

  /** 设计器页面（`/jmreport/index/<id>`）：没有列表页壳体，只做目录选择控件置灰 */
  function isDesignerPage() {
    return location.pathname.indexOf('/jmreport/index/') >= 0;
  }

  /**
   * 非列表页（设计器 / 预览）只注入了脚本、没有整套皮肤样式，
   * 这里把脚本自己要用的少量样式补上（置灰、提示条），其余一律不动。
   */
  function ensureSkinStyles() {
    if (document.querySelector('link[href*="erp-report-skin.css"]')) return;
    if (document.getElementById('erpSkinInlineStyle')) return;
    var style = document.createElement('style');
    style.id = 'erpSkinInlineStyle';
    style.textContent =
      '.category-tree .ivu-tree-title.erp-dir-locked,' +
      '.category-tree .ivu-tree-title.erp-dir-locked [title],' +
      '.move-category-tree .ivu-tree-title.erp-dir-locked,' +
      '.move-category-tree .ivu-tree-title.erp-dir-locked [title]' +
      '{color:#aab1bd !important;cursor:not-allowed}' +
      '.erp-select-root > .ivu-tree-title,.erp-select-root > .ivu-tree-arrow{display:none !important}' +
      '.erp-toast-stack{position:fixed;top:16px;left:50%;z-index:10000;display:flex;' +
      'flex-direction:column;align-items:center;gap:8px;transform:translateX(-50%);pointer-events:none}' +
      '.erp-export-toast{padding:10px 18px;border-radius:8px;background:rgba(31,41,55,.92);' +
      'box-shadow:0 6px 20px rgba(15,23,42,.18);color:#fff;font-size:13px;line-height:1.5;' +
      'max-width:78vw;text-align:center;word-break:break-word}';

    document.head.appendChild(style);
  }

  /* ------------------------------------ 设计器「预览」：复用 ERP 的预览弹窗 */

  /*
   * 积木的预览是工具条里的 `<a id="toolbarViewBtn" target="_blank">`，地址由
   * `xs.data.settings.viewUrl` 填。两个坑：
   *
   *   1. 报表**还没落库**（新建后没保存过）时，`$jm.excelGet` 拿不到数据、直接 return，
   *      `viewUrl` 一直是空串 → 点下去新开一个空白标签落到站点根；
   *   2. 就算地址有了，直接把 `/jmreport/view/<id>` 塞进 iframe 也没用：
   *      未保存的报表在库里不存在，预览页后端会抛
   *      `JimuReport.getSubmitForm() ... jimuReport is null`。
   *
   * 所以这里**不自己画预览弹窗**，而是：
   *   - 已落库：把地址交给 ERP 页面（`postMessage(__erpPreview)`），复用它的预览弹窗
   *     （与列表里报表卡片的「预览」完全同一套实现、同一套开关）；
   *   - 未落库：先触发积木自己的保存（`xs.sheet.saveReportData()`，保存后它会重载设计器），
   *     用 sessionStorage 记一个待预览标记，重载后自动打开预览。
   */

  var PREVIEW_PENDING_KEY = 'erp_report_preview_pending';

  function designerVm() {
    var el = document.querySelector('#app');
    return el && el.__vue__ ? el.__vue__ : null;
  }

  /** 报表 id（设计器地址里那段） */
  function designerReportId() {
    var match = location.pathname.match(/\/jmreport\/index\/(\d{10,})/);
    return match ? match[1] : '';
  }

  /**
   * 报表是否已经落库。
   *
   * 积木自己就是这么判的：`$jm.excelGet` 拿到数据才置 `reportPersisted = true`，
   * 没拿到就直接 return（连 `viewUrl` 都不设）。返回 `null` 表示还没判定完。
   *
   * 另外记一个「本次会话里我们已经保存成功过」的标记：iframe 里积木保存后不会重载
   * （`window.opener` 为空会抛异常，reload 走不到），`reportPersisted` 会一直是 false，
   * 不补这个标记的话每次点预览都会再触发一次保存。
   */
  var savedOnce = false;

  function reportPersisted() {
    var vm = designerVm();
    if (vm && vm.reportPersisted === true) return true;
    if (savedOnce) return true;
    if (!vm || typeof vm.reportPersisted !== 'boolean') return null;
    return vm.reportPersisted;
  }

  /** 预览地址：积木算好的优先，其次按页面里的报表 id 拼 */
  function previewTargetUrl() {
    try {
      var url = window.xs && window.xs.data && window.xs.data.settings && window.xs.data.settings.viewUrl;
      if (url && url.indexOf('/view/') >= 0) return url;
    } catch (err) {
      /* 继续用下面兜底 */
    }
    var id = designerReportId();
    return id ? location.origin + '/jmreport/view/' + id : '';
  }

  /**
   * 把预览交给 ERP 页面弹窗。
   *
   * 这就是 ReportDesignView.vue 里 `hookPreview` 用的同一个消息协议（`__erpPreview`），
   * 所以预览内容、打开关闭、加载状态与列表里点「预览」完全一致。
   * 只有在没有被 ERP 页面嵌着（单独打开设计器）时才退回新窗口。
   */
  function requestPreview(url) {
    if (!url) return false;
    var parentWin = window.parent;
    if (parentWin && parentWin !== window) {
      try {
        parentWin.postMessage({ __erpPreview: url }, location.origin);
        return true;
      } catch (err) {
        /* 跨域/被拦：走下面的兜底 */
      }
    }
    window.open(url, '_blank', 'noopener');
    return false;
  }

  /* ---------- 监听「保存」请求：保存成功后再打开预览 ---------- */

  /*
   * 为什么不用「等页面重载」：积木保存成功后会先 `window.opener.postMessage(...)`，
   * 在没有 opener 的 iframe 里（也就是本页嵌在 ERP 的「设计报表」弹窗里时）
   * 这句直接抛异常，后面的 `window.location.reload()` 根本不执行 ——
   * 报表其实已经落库，但页面还是「未保存」状态（`reportPersisted` 一直是 false）。
   * 所以这里直接盯 XHR：`/jmreport/save` 成功返回，就认为可以预览了。
   */
  var saveWaiters = [];
  var saveHookDone = false;

  function hookSaveRequests() {
    if (saveHookDone || !window.XMLHttpRequest) return;
    var proto = window.XMLHttpRequest.prototype;
    if (proto.__erpSaveHooked) {
      saveHookDone = true;
      return;
    }
    saveHookDone = true;
    proto.__erpSaveHooked = true;
    var rawOpen = proto.open;
    var rawSend = proto.send;
    proto.open = function (method, url) {
      this.__erpUrl = String(url || '');
      return rawOpen.apply(this, arguments);
    };
    proto.send = function () {
      var xhr = this;
      if (xhr.__erpUrl && xhr.__erpUrl.indexOf('/jmreport/save') >= 0) {
        xhr.addEventListener('load', function () {
          var ok = false;
          try {
            var body = JSON.parse(xhr.responseText || '{}');
            ok = !!(body && body.success);
          } catch (err) {
            ok = false;
          }
          if (ok) flushSaveWaiters();
        });
      }
      return rawSend.apply(this, arguments);
    };
  }

  function flushSaveWaiters() {
    var list = saveWaiters;
    saveWaiters = [];
    list.forEach(function (item) {
      clearTimeout(item.timer);
      // 留一拍让后端事务提交
      setTimeout(item.cb, 250);
    });
  }

  /** 等下一次「保存成功」；超时（30s，例如用户取消了保存面板）就静默放弃 */
  function waitNextSave(cb) {
    hookSaveRequests();
    var item = {
      cb: cb,
      timer: setTimeout(function () {
        saveWaiters = saveWaiters.filter(function (it) {
          return it !== item;
        });
      }, 30000),
    };
    saveWaiters.push(item);
  }

  /** 记下「保存完要自动预览」，重载后由 bootDesigner 消费（非 iframe 场景的兜底） */
  function markPreviewPending() {
    try {
      sessionStorage.setItem(PREVIEW_PENDING_KEY, JSON.stringify({ at: Date.now(), url: previewTargetUrl() }));
    } catch (err) {
      /* 隐私模式等：忽略 */
    }
  }

  /** 触发积木自己的保存（会 POST /jmreport/save；名称为空时先弹「报表信息」） */
  function saveThenPreview() {
    var xsObj = window.xs;
    if (!xsObj || !xsObj.sheet || typeof xsObj.sheet.saveReportData !== 'function') return false;
    var url = previewTargetUrl();
    markPreviewPending();
    waitNextSave(function () {
      savedOnce = true;
      try {
        sessionStorage.removeItem(PREVIEW_PENDING_KEY);
      } catch (err) {
        /* 忽略 */
      }
      requestPreview(url || previewTargetUrl());
    });
    toast('报表还没保存，保存后会自动打开预览…');
    xsObj.sheet.saveReportData();
    return true;
  }

  function consumePreviewPending() {
    var raw = '';
    try {
      raw = sessionStorage.getItem(PREVIEW_PENDING_KEY) || '';
      sessionStorage.removeItem(PREVIEW_PENDING_KEY);
    } catch (err) {
      return;
    }
    if (!raw) return;
    var info = null;
    try {
      info = JSON.parse(raw);
    } catch (err) {
      info = null;
    }
    if (!info || !info.url) return;
    // 超过 60 秒的标记不再生效（例如用户在保存弹窗里点了取消）
    if (Date.now() - Number(info.at || 0) > 60000) return;
    setTimeout(function () {
      requestPreview(info.url);
    }, 1200);
  }

  /**
   * 拦下设计器工具条的「预览」按钮。
   *
   * 任何情况下都不新开窗口：已保存 → 把地址交给 ERP 的预览弹窗（和列表里点「预览」同一套）；
   * 未保存 → 先走积木自己的保存，保存成功后再开预览。
   */
  function onPreviewClick(event) {
    if (!event.target || !event.target.closest) return;
    var hit = event.target.closest('#toolbarViewBtn') || event.target.closest('.jm-sheet-toolbar-btn.view');
    if (!hit) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();

    var persisted = reportPersisted();
    if (persisted === null) {
      // 页面还在加载（`reportPersisted` 还没判定完）：等它出结果，最多 1.5 秒
      var tries = 0;
      var timer = setInterval(function () {
        tries += 1;
        var now = reportPersisted();
        if (now === null && tries < 15) return;
        clearInterval(timer);
        handlePreviewRequest(now === true);
      }, 100);
      return;
    }
    handlePreviewRequest(persisted);
  }

  function handlePreviewRequest(persisted) {
    var url = previewTargetUrl();
    if (persisted && url) {
      requestPreview(url);
      return;
    }
    // 未保存：先保存，保存成功后自动打开预览
    if (saveThenPreview()) return;
    toast('报表还没保存，请先保存后再预览');
  }

  function bindPreviewGuard() {
    if (document.body.dataset.erpPreviewGuard === '1') return;
    document.body.dataset.erpPreviewGuard = '1';
    document.addEventListener('click', onPreviewClick, true);
  }

  function bootDesigner() {
    ensureSkinStyles();
    bindPreviewGuard();
    consumePreviewPending();
    var pendingDesigner = null;
    if (window.MutationObserver) {
      new MutationObserver(function () {
        if (pendingDesigner) return;
        pendingDesigner = setTimeout(function () {
          pendingDesigner = null;
          syncSelectorLocks();
        }, 200);
      }).observe(document.body, { childList: true, subtree: true });
    }
    syncSelectorLocks();
  }

  var watchTries = 0;

  function watch() {
    if (!pane()) {
      if (isDesignerPage()) {
        bootDesigner();
        return;
      }
      // 预览 / 分享页这些没有列表壳体：等一会儿就放弃，不要一直轮询
      watchTries += 1;
      if (watchTries > 40) return;
      setTimeout(watch, 500);
      return;
    }
    if (window.MutationObserver) {
      // 勾选会改 item.checked → 复选框 class 变化，所以必须连 attributes 一起观察
      new MutationObserver(schedule).observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ['class', 'disabled'],
      });
    }
  }

  document.addEventListener('click', schedule, true);
  window.addEventListener('resize', schedule);
  window.addEventListener('load', schedule);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  watch();
})();
