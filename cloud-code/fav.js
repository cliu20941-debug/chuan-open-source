/** fav.js — 文案收藏 + 注册用户列表（Back4app Cloud Code）
 * 由 main.js require('./fav.js'); 引入。无任何密码/密钥/授权码。
 * WenanFav 类只允许 Cloud Code 用 masterKey 读写，客户端直连一律拒绝；
 * 收藏走 saveWenanFav，自己的收藏走 listMyFavs，注册用户列表走 listUsers（仅 Admin 角色）。
 */
'use strict';

async function ensureWenanFavSchema() {
  try {
    const schema = new Parse.Schema('WenanFav');
    schema.addString('text');
    schema.addString('cat');
    schema.addString('source');
    schema.addPointer('user', '_User');
    // 全部客户端权限关掉，只留 masterKey（Cloud Code）读写
    schema.setCLP({
      find: {}, get: {}, create: {}, update: {}, delete: {}, addField: {},
    });
    await schema.save(null, { useMasterKey: true });
  } catch (e) {
    // 类已存在时 save 会报错，忽略即可（CLP 已按首次创建时的设定保留）
  }
}

async function isAdmin(user) {
  const roleQ = new Parse.Query(Parse.Role);
  roleQ.equalTo('name', 'Admin');
  const role = await roleQ.first({ useMasterKey: true });
  if (!role) return false;
  const userQ = role.getUsers().query();
  userQ.equalTo('objectId', user.id);
  const found = await userQ.first({ useMasterKey: true });
  return !!found;
}

Parse.Cloud.define('saveWenanFav', async (request) => {
  const user = request.user;
  if (!user) throw new Parse.Error(Parse.Error.OBJECT_NOT_FOUND, '请先登录');
  const text = String((request.params && request.params.text) || '').trim();
  const cat = String((request.params && request.params.cat) || '').slice(0, 40);
  const source = String((request.params && request.params.source) || '').slice(0, 120);
  if (!text || text.length > 500) throw new Parse.Error(Parse.Error.VALIDATION_ERROR, '文案内容不对');
  await ensureWenanFavSchema();
  const dupQ = new Parse.Query('WenanFav');
  dupQ.equalTo('user', user);
  dupQ.equalTo('text', text);
  const dup = await dupQ.first({ useMasterKey: true });
  if (dup) return { success: true, already: true };
  const fav = new Parse.Object('WenanFav');
  fav.set('user', user);
  fav.set('text', text);
  fav.set('cat', cat);
  fav.set('source', source);
  await fav.save(null, { useMasterKey: true });
  const countQ = new Parse.Query('WenanFav');
  countQ.equalTo('user', user);
  const count = await countQ.count({ useMasterKey: true });
  return { success: true, already: false, count: count };
});

Parse.Cloud.define('listMyFavs', async (request) => {
  const user = request.user;
  if (!user) throw new Parse.Error(Parse.Error.OBJECT_NOT_FOUND, '请先登录');
  const q = new Parse.Query('WenanFav');
  q.equalTo('user', user);
  q.descending('createdAt');
  q.limit(100);
  const rows = await q.find({ useMasterKey: true });
  return {
    favs: rows.map((r) => ({
      text: r.get('text'), cat: r.get('cat'), source: r.get('source'),
      createdAt: r.createdAt ? r.createdAt.toISOString() : null,
    })),
  };
});

Parse.Cloud.define('listUsers', async (request) => {
  const user = request.user;
  if (!user) throw new Parse.Error(Parse.Error.OBJECT_NOT_FOUND, '请先登录');
  if (!(await isAdmin(user))) throw new Parse.Error(Parse.Error.OPERATION_FORBIDDEN, '只有管理员能看注册用户');
  const q = new Parse.Query(Parse.User);
  q.descending('createdAt');
  q.limit(200);
  q.select('username', 'email', 'createdAt');
  const rows = await q.find({ useMasterKey: true });
  return {
    users: rows.map((u) => ({
      objectId: u.id,
      username: u.get('username'),
      email: u.get('email') || null,
      createdAt: u.createdAt ? u.createdAt.toISOString() : null,
    })),
  };
});

Parse.Cloud.define('listFavsAdmin', async (request) => {
  const user = request.user;
  if (!user) throw new Parse.Error(Parse.Error.OBJECT_NOT_FOUND, '请先登录');
  if (!(await isAdmin(user))) throw new Parse.Error(Parse.Error.OPERATION_FORBIDDEN, '只有管理员能看收藏');
  const q = new Parse.Query('WenanFav');
  q.descending('createdAt');
  q.limit(200);
  q.include('user');
  const rows = await q.find({ useMasterKey: true });
  return {
    favs: rows.map((r) => ({
      username: r.get('user') ? r.get('user').get('username') : null,
      text: r.get('text'), cat: r.get('cat'),
      createdAt: r.createdAt ? r.createdAt.toISOString() : null,
    })),
  };
});
