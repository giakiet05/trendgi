// Run explicitly with mongosh inside the existing MongoDB container. Redirect
// stdout to a new private env file (deploy/.env.processor); never print the generated credential.
const databaseName = 'trend_detection';
const applicationUser = 'socitrend_processor';
const admin = db.getSiblingDB('admin');
admin.auth(process.env.MONGO_INITDB_ROOT_USERNAME, process.env.MONGO_INITDB_ROOT_PASSWORD);
const database = db.getSiblingDB(databaseName);
if (database.getUser(applicationUser)) {
  throw new Error('Processor user already exists; reuse its existing private env file.');
}
const password = require('crypto').randomBytes(32).toString('hex');
// readWrite covers the collections and indexes the worker creates; nothing outside this database.
database.createUser({ user: applicationUser, pwd: password, roles: [{ role: 'readWrite', db: databaseName }] });
print(`PROCESSOR_MONGODB_URI=mongodb://${applicationUser}:${password}@mongodb:27017/${databaseName}?authSource=${databaseName}`);
