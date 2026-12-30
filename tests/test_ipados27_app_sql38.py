# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the probe's SQLite function with real in-memory writes and rollback."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "tools/tb321fu-app27/AppSuite27.h"
HARNESS = r"""
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#include <sqlite3.h>

enum { Clean, RestoreOne, MoveOne, HighKey, LowKey, Commit, Cases };
static int mode;
static int exec_test(sqlite3 *db, const char *sql, sqlite3_callback cb, void *ctx, char **error) {
    if (!strcmp(sql, "ROLLBACK") && mode == Commit) sql = "COMMIT";
    int rc = sqlite3_exec(db, sql, cb, ctx, error);
    if (rc != SQLITE_OK) return rc;
    if ((mode == RestoreOne || mode == MoveOne) && strstr(sql, "CREATE TABLE sample")) {
        // SQLite still reports two changes for the outer statement.
        return sqlite3_exec(db, mode == RestoreOne ?
            "CREATE TRIGGER normalize AFTER UPDATE OF label ON sample "
            "WHEN NEW.id=2 AND NEW.label='discard' BEGIN "
            "UPDATE sample SET label=OLD.label WHERE id=NEW.id; END" :
            "CREATE TRIGGER relocate AFTER UPDATE OF label ON sample WHEN NEW.id=2 BEGIN "
            "UPDATE sample SET id=id+4294967296 WHERE id=NEW.id; END", NULL, NULL, NULL);
    }
    if (!strcmp(sql, "ROLLBACK") && (mode == HighKey || mode == LowKey)) {
        return sqlite3_exec(db, mode == HighKey ?
            "UPDATE sample SET id=id+4294967296 WHERE id=2" :
            "UPDATE sample SET id=id-4294967296 WHERE id=1", NULL, NULL, NULL);
    }
    return SQLITE_OK;
}
#define sqlite3_exec exec_test
// INSERT PROBE
int main(void) {
    for (mode=Clean; mode<Cases; ++mode) {
        struct AppSuite s = {0};
        suite_sql(&s);
        printf("%s %u\n", s.sql, s.rows);
    }
    return 0;
}
"""


def fixture():
    source = SOURCE.read_text()
    start = source.index("static void suite_sql(")
    code = source[source.index("struct AppSuite {"):source.index("\n#if TB_APP_TEXT_STEPS", start)]
    return HARNESS.replace("// INSERT PROBE", code)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("cc"), "requires macOS SDK")
class TransactionChecks(unittest.TestCase):
    def test_changes_and_rowid(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "sql"
            env = dict(os.environ, TMPDIR=temp)
            env.pop("SDKROOT", None)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-x", "c", "-", "-lsqlite3", "-o", exe], input=fixture(),
                           env=env, text=True, timeout=30, check=True)
            result = subprocess.check_output([exe], text=True, env=env, timeout=5)
            self.assertEqual(result.splitlines(), [
                "ok 2", "transaction 0", "transaction 0", "verify 1", "verify 0", "verify 0"])


if __name__ == "__main__":
    unittest.main()
