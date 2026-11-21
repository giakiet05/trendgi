// Run explicitly with mongosh inside the existing MongoDB container. Append stdout to the private
// deploy/.env (see deploy/README.md); never print the generated credential.
const databaseName = 'trend_detection';
const applicationUser = 'socitrend_server';
const admin = db.getSiblingDB('admin');
admin.auth(process.env.MONGO_INITDB_ROOT_USERNAME, process.env.MONGO_INITDB_ROOT_PASSWORD);
const database = db.getSiblingDB(databaseName);
if (database.getUser(applicationUser)) {
  throw new Error('Server user already exists; reuse its existing private env file.');
}
const password = require('crypto').randomBytes(32).toString('hex');
database.createUser({ user: applicationUser, pwd: password, roles: [{ role: 'readWrite', db: databaseName }] });
const now = new Date();
for (const source of ['threads', 'tiktok', 'youtube', 'news']) {
  database.scraper_configs.updateOne({ _id: source }, { $setOnInsert: {
    is_enabled: true,
    schedule: { is_enabled: false, timezone: 'Asia/Ho_Chi_Minh', anchor_time: '00:00', interval_minutes: 360 },
    runtime_overrides: null, revision: NumberLong(1), created_at: now, updated_at: now,
  } }, { upsert: true });
}
print(`SERVER_MONGODB_URI=mongodb://${applicationUser}:${password}@mongodb:27017/${databaseName}?authSource=${databaseName}`);
print(`SERVER_MONGODB_DATABASE=${databaseName}`);
