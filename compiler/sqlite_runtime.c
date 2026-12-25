#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

static _Thread_local char terse_sqlite_open_error[512];

static sqlite3 *terse_sqlite_db(int64_t handle) {
    return (sqlite3 *)(intptr_t)handle;
}

static sqlite3_stmt *terse_sqlite_stmt(int64_t handle) {
    return (sqlite3_stmt *)(intptr_t)handle;
}

static int64_t terse_sqlite_status(int rc) {
    return rc == SQLITE_OK ? 0 : -1;
}

int64_t terse_sqlite_open(const char *path) {
    sqlite3 *db = NULL;
    int rc = sqlite3_open(path ? path : "", &db);
    if (rc != SQLITE_OK) {
        const char *message = db ? sqlite3_errmsg(db) : sqlite3_errstr(rc);
        snprintf(terse_sqlite_open_error, sizeof(terse_sqlite_open_error), "%s", message);
        if (db) sqlite3_close(db);
        return 0;
    }
    terse_sqlite_open_error[0] = '\0';
    return (int64_t)(intptr_t)db;
}

int64_t terse_sqlite_close(int64_t handle) {
    sqlite3 *db = terse_sqlite_db(handle);
    return db ? terse_sqlite_status(sqlite3_close(db)) : -1;
}

const char *terse_sqlite_error(int64_t handle) {
    sqlite3 *db = terse_sqlite_db(handle);
    if (db) return sqlite3_errmsg(db);
    return terse_sqlite_open_error[0] ? terse_sqlite_open_error : "database is not open";
}

int64_t terse_sqlite_prepare(int64_t handle, const char *sql) {
    sqlite3 *db = terse_sqlite_db(handle);
    sqlite3_stmt *statement = NULL;
    if (!db || !sql) return 0;
    if (sqlite3_prepare_v2(db, sql, -1, &statement, NULL) != SQLITE_OK) {
        if (statement) sqlite3_finalize(statement);
        return 0;
    }
    return (int64_t)(intptr_t)statement;
}

int64_t terse_sqlite_finalize(int64_t handle) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? terse_sqlite_status(sqlite3_finalize(statement)) : -1;
}

int64_t terse_sqlite_step(int64_t handle) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    if (!statement) return -1;
    int rc = sqlite3_step(statement);
    if (rc == SQLITE_ROW) return 1;
    if (rc == SQLITE_DONE) return 0;
    return -1;
}

int64_t terse_sqlite_reset(int64_t handle) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? terse_sqlite_status(sqlite3_reset(statement)) : -1;
}

int64_t terse_sqlite_clear_bindings(int64_t handle) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? terse_sqlite_status(sqlite3_clear_bindings(statement)) : -1;
}

int64_t terse_sqlite_bind_text(int64_t handle, int64_t index, const char *value) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    if (!statement || !value) return -1;
    return terse_sqlite_status(
        sqlite3_bind_text(statement, (int)index, value, -1, SQLITE_TRANSIENT)
    );
}

int64_t terse_sqlite_bind_int(int64_t handle, int64_t index, int64_t value) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    if (!statement) return -1;
    return terse_sqlite_status(sqlite3_bind_int64(statement, (int)index, value));
}

int64_t terse_sqlite_bind_double(int64_t handle, int64_t index, double value) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    if (!statement) return -1;
    return terse_sqlite_status(sqlite3_bind_double(statement, (int)index, value));
}

int64_t terse_sqlite_bind_null(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement
        ? terse_sqlite_status(sqlite3_bind_null(statement, (int)index))
        : -1;
}

int64_t terse_sqlite_column_count(int64_t handle) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? sqlite3_column_count(statement) : 0;
}

const char *terse_sqlite_column_name(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    const char *name = statement ? sqlite3_column_name(statement, (int)index) : NULL;
    return name ? name : "";
}

int64_t terse_sqlite_column_type(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    if (!statement) return 5;
    switch (sqlite3_column_type(statement, (int)index)) {
        case SQLITE_INTEGER: return 1;
        case SQLITE_FLOAT: return 2;
        case SQLITE_TEXT: return 3;
        case SQLITE_BLOB: return 4;
        default: return 5;
    }
}

bool terse_sqlite_column_is_null(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return !statement || sqlite3_column_type(statement, (int)index) == SQLITE_NULL;
}

const char *terse_sqlite_column_text(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    const unsigned char *text = statement ? sqlite3_column_text(statement, (int)index) : NULL;
    return text ? (const char *)text : "";
}

int64_t terse_sqlite_column_int(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? sqlite3_column_int64(statement, (int)index) : 0;
}

double terse_sqlite_column_double(int64_t handle, int64_t index) {
    sqlite3_stmt *statement = terse_sqlite_stmt(handle);
    return statement ? sqlite3_column_double(statement, (int)index) : 0.0;
}

int64_t terse_sqlite_changes(int64_t handle) {
    sqlite3 *db = terse_sqlite_db(handle);
    return db ? sqlite3_changes64(db) : 0;
}

int64_t terse_sqlite_last_insert_rowid(int64_t handle) {
    sqlite3 *db = terse_sqlite_db(handle);
    return db ? sqlite3_last_insert_rowid(db) : 0;
}
