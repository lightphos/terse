#include <libpq-fe.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    PGconn *connection;
    int64_t changes;
    int64_t last_insert_oid;
} terse_pgsql_connection;

typedef struct {
    terse_pgsql_connection *connection;
    char name[64];
    int parameter_count;
    char **values;
    PGresult *result;
    int row_index;
    int has_current_row;
    int executed;
    int completed;
} terse_pgsql_statement;

static _Thread_local char terse_pgsql_open_error[512];
static _Atomic uint64_t terse_pgsql_statement_counter = 1;

static char *terse_pgsql_copy_string(const char *text) {
    if (!text) return NULL;
    size_t size = strlen(text) + 1;
    char *copy = malloc(size);
    if (copy) memcpy(copy, text, size);
    return copy;
}

static terse_pgsql_connection *terse_pgsql_db(int64_t handle) {
    return (terse_pgsql_connection *)(intptr_t)handle;
}

static terse_pgsql_statement *terse_pgsql_stmt(int64_t handle) {
    return (terse_pgsql_statement *)(intptr_t)handle;
}

static void terse_pgsql_clear_result(terse_pgsql_statement *statement) {
    if (statement && statement->result) {
        PQclear(statement->result);
        statement->result = NULL;
    }
}

static void terse_pgsql_free_values(terse_pgsql_statement *statement) {
    if (!statement || !statement->values) return;
    for (int i = 0; i < statement->parameter_count; i++) {
        free(statement->values[i]);
        statement->values[i] = NULL;
    }
}

static int64_t terse_pgsql_set_value(
    terse_pgsql_statement *statement,
    int64_t index,
    char *value
) {
    if (!statement || index < 1 || index > statement->parameter_count) {
        free(value);
        return -1;
    }
    free(statement->values[index - 1]);
    statement->values[index - 1] = value;
    return 0;
}

int64_t terse_pgsql_open(const char *dsn) {
    PGconn *connection = PQconnectdb(dsn ? dsn : "");
    if (!connection || PQstatus(connection) != CONNECTION_OK) {
        const char *message = connection ? PQerrorMessage(connection) : "connection allocation failed";
        snprintf(
            terse_pgsql_open_error,
            sizeof(terse_pgsql_open_error),
            "%s",
            message ? message : "PostgreSQL connection failed"
        );
        if (connection) PQfinish(connection);
        return 0;
    }
    terse_pgsql_open_error[0] = '\0';
    terse_pgsql_connection *db = calloc(1, sizeof(*db));
    if (!db) {
        snprintf(terse_pgsql_open_error, sizeof(terse_pgsql_open_error), "out of memory");
        PQfinish(connection);
        return 0;
    }
    db->connection = connection;
    return (int64_t)(intptr_t)db;
}

int64_t terse_pgsql_close(int64_t handle) {
    terse_pgsql_connection *db = terse_pgsql_db(handle);
    if (!db) return -1;
    PQfinish(db->connection);
    free(db);
    return 0;
}

const char *terse_pgsql_error(int64_t handle) {
    terse_pgsql_connection *db = terse_pgsql_db(handle);
    if (db && db->connection) return PQerrorMessage(db->connection);
    return terse_pgsql_open_error[0] ? terse_pgsql_open_error : "database is not open";
}

int64_t terse_pgsql_prepare(int64_t handle, const char *sql) {
    terse_pgsql_connection *db = terse_pgsql_db(handle);
    if (!db || !db->connection || !sql) return 0;

    uint64_t id = atomic_fetch_add(&terse_pgsql_statement_counter, 1);
    terse_pgsql_statement *statement = calloc(1, sizeof(*statement));
    if (!statement) return 0;
    statement->connection = db;
    snprintf(statement->name, sizeof(statement->name), "terse_stmt_%" PRIu64, id);

    PGresult *result = PQprepare(db->connection, statement->name, sql, 0, NULL);
    if (!result || PQresultStatus(result) != PGRES_COMMAND_OK) {
        if (result) PQclear(result);
        free(statement);
        return 0;
    }

    statement->parameter_count = PQnparams(result);
    if (statement->parameter_count > 0) {
        statement->values = calloc((size_t)statement->parameter_count, sizeof(char *));
        if (!statement->values) {
            char query[96];
            snprintf(query, sizeof(query), "DEALLOCATE %s", statement->name);
            PGresult *deallocate = PQexec(db->connection, query);
            if (deallocate) PQclear(deallocate);
            PQclear(result);
            free(statement);
            return 0;
        }
    }
    PQclear(result);
    return (int64_t)(intptr_t)statement;
}

int64_t terse_pgsql_finalize(int64_t handle) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement) return -1;
    terse_pgsql_clear_result(statement);

    char query[96];
    snprintf(query, sizeof(query), "DEALLOCATE %s", statement->name);
    PGresult *result = PQexec(statement->connection->connection, query);
    int64_t status =
        result && PQresultStatus(result) == PGRES_COMMAND_OK ? 0 : -1;
    if (result) PQclear(result);

    terse_pgsql_free_values(statement);
    free(statement->values);
    free(statement);
    return status;
}

int64_t terse_pgsql_step(int64_t handle) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement || !statement->connection || !statement->connection->connection) {
        return -1;
    }
    if (statement->completed) return 0;

    if (!statement->result && !statement->executed) {
        statement->executed = 1;
        statement->result = PQexecPrepared(
            statement->connection->connection,
            statement->name,
            statement->parameter_count,
            (const char *const *)statement->values,
            NULL,
            NULL,
            0
        );
        if (!statement->result) {
            statement->completed = 1;
            return -1;
        }

        ExecStatusType status = PQresultStatus(statement->result);
        if (status != PGRES_TUPLES_OK && status != PGRES_COMMAND_OK) {
            terse_pgsql_clear_result(statement);
            statement->completed = 1;
            return -1;
        }
        statement->connection->changes =
            strtoll(PQcmdTuples(statement->result), NULL, 10);
        statement->connection->last_insert_oid =
            (int64_t)PQoidValue(statement->result);
        if (status == PGRES_COMMAND_OK) {
            terse_pgsql_clear_result(statement);
            statement->completed = 1;
            return 0;
        }
    }

    if (!statement->result) {
        statement->completed = 1;
        return 0;
    }
    if (statement->has_current_row) statement->row_index++;
    if (statement->row_index < PQntuples(statement->result)) {
        statement->has_current_row = 1;
        return 1;
    }

    terse_pgsql_clear_result(statement);
    statement->completed = 1;
    return 0;
}

int64_t terse_pgsql_reset(int64_t handle) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement) return -1;
    terse_pgsql_clear_result(statement);
    statement->row_index = 0;
    statement->has_current_row = 0;
    statement->executed = 0;
    statement->completed = 0;
    return 0;
}

int64_t terse_pgsql_clear_bindings(int64_t handle) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement) return -1;
    terse_pgsql_free_values(statement);
    return 0;
}

int64_t terse_pgsql_bind_text(int64_t handle, int64_t index, const char *value) {
    char *copy = terse_pgsql_copy_string(value);
    if (value && !copy) return -1;
    return terse_pgsql_set_value(
        terse_pgsql_stmt(handle),
        index,
        copy
    );
}

int64_t terse_pgsql_bind_int(int64_t handle, int64_t index, int64_t value) {
    char text[32];
    snprintf(text, sizeof(text), "%" PRId64, value);
    char *copy = terse_pgsql_copy_string(text);
    if (!copy) return -1;
    return terse_pgsql_set_value(
        terse_pgsql_stmt(handle), index, copy
    );
}

int64_t terse_pgsql_bind_double(int64_t handle, int64_t index, double value) {
    char text[64];
    snprintf(text, sizeof(text), "%.17g", value);
    char *copy = terse_pgsql_copy_string(text);
    if (!copy) return -1;
    return terse_pgsql_set_value(
        terse_pgsql_stmt(handle), index, copy
    );
}

int64_t terse_pgsql_bind_null(int64_t handle, int64_t index) {
    return terse_pgsql_set_value(terse_pgsql_stmt(handle), index, NULL);
}

int64_t terse_pgsql_column_count(int64_t handle) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    return statement && statement->result ? PQnfields(statement->result) : 0;
}

const char *terse_pgsql_column_name(int64_t handle, int64_t index) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement || !statement->result || index < 0 ||
        index >= PQnfields(statement->result)) return "";
    const char *name = PQfname(statement->result, (int)index);
    return name ? name : "";
}

int64_t terse_pgsql_column_type(int64_t handle, int64_t index) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement || !statement->result || index < 0 ||
        index >= PQnfields(statement->result)) return 5;
    if (PQgetisnull(statement->result, statement->row_index, (int)index)) return 5;

    Oid type = PQftype(statement->result, (int)index);
    if (type == 16 || type == 20 || type == 21 || type == 23) return 1;
    if (type == 700 || type == 701 || type == 1700) return 2;
    if (type == 17) return 4;
    return 3;
}

bool terse_pgsql_column_is_null(int64_t handle, int64_t index) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    return !statement || !statement->result || index < 0 ||
        index >= PQnfields(statement->result) ||
        PQgetisnull(statement->result, statement->row_index, (int)index);
}

const char *terse_pgsql_column_text(int64_t handle, int64_t index) {
    terse_pgsql_statement *statement = terse_pgsql_stmt(handle);
    if (!statement || !statement->result || index < 0 ||
        index >= PQnfields(statement->result) ||
        PQgetisnull(statement->result, statement->row_index, (int)index)) return "";
    return PQgetvalue(statement->result, statement->row_index, (int)index);
}

int64_t terse_pgsql_column_int(int64_t handle, int64_t index) {
    const char *text = terse_pgsql_column_text(handle, index);
    return text[0] ? strtoll(text, NULL, 10) : 0;
}

double terse_pgsql_column_double(int64_t handle, int64_t index) {
    const char *text = terse_pgsql_column_text(handle, index);
    return text[0] ? strtod(text, NULL) : 0.0;
}

int64_t terse_pgsql_changes(int64_t handle) {
    terse_pgsql_connection *db = terse_pgsql_db(handle);
    return db ? db->changes : 0;
}

int64_t terse_pgsql_last_insert_rowid(int64_t handle) {
    terse_pgsql_connection *db = terse_pgsql_db(handle);
    return db ? db->last_insert_oid : 0;
}
