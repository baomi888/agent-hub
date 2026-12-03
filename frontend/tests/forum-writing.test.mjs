import assert from 'node:assert/strict';
import { test } from 'node:test';
import { conversationArticle, pickedConversationArticle, articleText, markdownArticle, publishArticle, emptyArticle } from '../src/lib/forumArticle.ts';
import { saveDraft, readDraft, removeDraft, createDraft, draftIdentity, browserDraftIdentity } from '../src/lib/forumDraft.ts';

const memory = () => {
  const values = new Map();
  return { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k) };
};
const walk = node => [node, ...(node.content ?? []).flatMap(walk)];

test('Markdown retains headings, code, lists and GFM tables as editable nodes', () => {
  const article = markdownArticle('# 方法\n\n1. 第一步\n2. 第二步\n\n```python\nprint(1)\n```\n\n| 名称 | 值 |\n| --- | --- |\n| a | b |');
  const nodes = walk(article.doc);
  for (const type of ['heading', 'orderedList', 'codeBlock', 'table', 'tableHeader', 'tableCell']) assert.ok(nodes.some(n => n.type === type), type);
  assert.match(articleText(article), /print\(1\)/);
});

test('unsafe or private links become readable text and external images become links', () => {
  const article = markdownArticle('[危险](javascript:alert(1)) [原文](/api/kb/private/file) ![图](https://example.com/a.png)');
  const nodes = walk(article.doc);
  const links = nodes.flatMap(n => n.marks ?? []).filter(m => m.type === 'link');
  assert.deepEqual(links.map(m => m.attrs.href), ['https://example.com/a.png']);
  assert.ok(!nodes.some(n => n.type === 'image'));
  assert.match(articleText(article), /危险/);
});

test('imported links obey the same protocol and credential rules as publishing', () => {
  const article = markdownArticle('[登录](https://user:secret@example.com) [无邮箱](mailto:alice) [正常](mailto:alice@example.com)');
  const links = walk(article.doc).flatMap(node => node.marks ?? []).filter(mark => mark.type === 'link');
  assert.deepEqual(links.map(mark => mark.attrs.href), ['mailto:alice@example.com']);
});

test('conversation imports a click-time role ordered snapshot and public sources only', () => {
  const result = conversationArticle('复习方法', [
    { role: 'user', content: '怎么复习？', attachments: [{ url: '/private/x' }] },
    { role: 'assistant', content: '## 第一步\n练习题[1]', stopped: true, webSources: [{ title: '公开来源', url: 'https://example.com/source' }] },
    { role: 'assistant', content: '', error: 'network error' },
  ]);
  assert.equal(result.title, '复习方法');
  const text = articleText(result.article);
  assert.ok(text.indexOf('我') < text.indexOf('怎么复习？'));
  assert.ok(text.indexOf('知穗') > text.indexOf('怎么复习？'));
  assert.match(text, /回答已中断/);
  assert.match(text, /公开来源/);
  assert.ok(!text.includes('/private/x'));
  assert.ok(result.notices.some(n => n.includes('附件')));
});

test('streaming conversation cannot be exported and long text is preserved', () => {
  assert.throws(() => conversationArticle('标题', [{ role: 'assistant', content: '还在生成', streaming: true }]), /完成/);
  const content = '文'.repeat(21000);
  const result = conversationArticle('标题', [{ role: 'assistant', content }]);
  assert.ok(articleText(result.article).includes(content));
});

test('conversation import preserves array indexing and fenced code exactly', () => {
  const code = 'arr[1]\nresult = table[2]';
  const result = conversationArticle('代码', [{ role: 'user', content: '为什么 arr[1] 报错？' }, { role: 'assistant', content: '```python\n' + code + '\n```' }]);
  const nodes = walk(result.article.doc);
  assert.equal(nodes.find(node => node.type === 'codeBlock').content[0].text, code);
  assert.match(articleText(result.article), /为什么 arr\[1\] 报错/);
});

test('publish strips transient image state and rejects unresolved images', () => {
  const article = { version: 1, doc: { type: 'doc', content: [
    { type: 'image', attrs: { id: 'stable', hash: '0123456789abcdef', width: 12, height: 8, caption: '步骤', status: 'ready', error: '' } },
  ] } };
  assert.deepEqual(publishArticle(article).doc.content[0].attrs, { hash: '0123456789abcdef', width: 12, height: 8, caption: '步骤' });
  article.doc.content[0].attrs.status = 'uploading';
  assert.throws(() => publishArticle(article), /图片/);
});

test('drafts are identity scoped, independently identified and removal is targeted', () => {
  const storage = memory();
  const a = createDraft('a', '标题', emptyArticle());
  a.tags = '微积分 复习';
  const b = createDraft('a', '另外', emptyArticle());
  assert.notEqual(a.id, b.id);
  saveDraft(storage, a); saveDraft(storage, b);
  assert.equal(readDraft(storage, 'a', a.id).title, '标题');
  assert.equal(readDraft(storage, 'a', a.id).tags, '微积分 复习');
  assert.equal(readDraft(storage, 'b', a.id), null);
  removeDraft(storage, 'a', a.id);
  assert.equal(readDraft(storage, 'a', a.id), null);
  assert.equal(readDraft(storage, 'a', b.id).title, '另外');
  assert.notEqual(draftIdentity(null, 'device-a'), draftIdentity(null, 'device-b'));
});

test('draft quota errors propagate and corrupt stored drafts are ignored', () => {
  const storage = memory();
  const draft = createDraft('a', '标题', emptyArticle());
  assert.throws(() => saveDraft({ ...storage, setItem() { throw new Error('quota'); } }, draft), /quota/);
  saveDraft(storage, draft);
  const rawGet = storage.getItem;
  storage.getItem = key => rawGet(key) ? '{broken' : null;
  assert.equal(readDraft(storage, 'a', draft.id), null);
});

// ★ 2026-12-02：多选态「分享到论坛」只带选中的那几轮。
// 原来右上角一点就把整段对话灌进编辑器，用户还得手动删掉不要的部分。
test('picked sharing keeps only the chosen turns, in conversation order', () => {
  const all = [
    { role: 'user', content: '第一问', at: 100 },
    { role: 'assistant', content: '第一答', at: 200 },
    { role: 'user', content: '第二问', at: 300 },
    { role: 'assistant', content: '第二答', at: 400 },
  ];
  // 故意按"倒着勾"传进来，验证输出仍按对话原顺序，不是勾选顺序
  const picked = [all[3], all[2]];
  const { article } = pickedConversationArticle('复习', picked);
  const text = articleText(article);
  assert.match(text, /第二问/, '选中的提问要在');
  assert.match(text, /第二答/, '选中的回答要在');
  assert.doesNotMatch(text, /第一问/, '没选的不能被带进去');
  assert.ok(text.indexOf('第二问') < text.indexOf('第二答'), '顺序要跟对话一致');
});

test('picked sharing refuses an empty selection instead of writing an empty article', () => {
  assert.throws(() => pickedConversationArticle('空', []), /请先选择/);
});

test('whole-conversation sharing still works after the refactor', () => {
  const article = conversationArticle('全部', [
    { role: 'user', content: '问一' },
    { role: 'assistant', content: '答一' },
  ]);
  const text = articleText(article.article);
  assert.match(text, /问一/);
  assert.match(text, /答一/);
});

// ★ 2026-12-03：草稿身份必须一致，否则「草稿已丢失」。
// 事故：ChatArea 的多选分享当时写死 browserDraftIdentity(null)，
// 存成 anon:设备id；写作页却按 user:xxx 去读，readDraft 校验身份不符 → 返回 null。
test('a draft saved as one identity cannot be read back as another', () => {
  const store = memory();
  const anonDraft = createDraft('anon:dev-1', '按未登录存的', emptyArticle(), true, []);
  saveDraft(store, anonDraft);
  // 写作页是按登录身份读的 —— 读不到，正是线上那个「草稿已丢失」
  assert.equal(readDraft(store, 'user:u1', anonDraft.id), null, '身份不符必须读不到（这是校验的意义）');
  // 同一身份才读得到
  assert.equal(readDraft(store, 'anon:dev-1', anonDraft.id)?.title, '按未登录存的');
});

test('logged-in identity resolves to user:<id> so writer and sharer agree', () => {
  // browserDraftIdentity 是两边共用的唯一口径，登录后必须稳定返回 user:<id>
  assert.equal(browserDraftIdentity('u1'), 'user:u1');
  assert.equal(browserDraftIdentity('u1'), browserDraftIdentity('u1'), '同一用户两次必须一致');
});
