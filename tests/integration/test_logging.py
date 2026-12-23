import json
import logging
import traceback

import pytest
import sqlalchemy
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.core import logging as logging_module

pytestmark = pytest.mark.anyio

_ROW_VALUE = "my-secret-prompt"


@pytest.mark.parametrize(
    ("insert", "main_message"),
    [
        (
            "INSERT INTO log_check (k, required) VALUES (:value, 'b')",
            'duplicate key value violates unique constraint "uq_log_check_k"',
        ),
        (
            "INSERT INTO log_check (k) VALUES (:value || '-2')",
            'null value in column "required"',
        ),
    ],
)
async def test_constraint_violation_logs_no_row_values(
    db_session: AsyncSession, insert: str, main_message: str
) -> None:
    await db_session.execute(
        sqlalchemy.text(
            "CREATE TEMPORARY TABLE log_check ("
            "k text CONSTRAINT uq_log_check_k UNIQUE, required text NOT NULL)"
        )
    )
    row = {"value": _ROW_VALUE}
    await db_session.execute(
        sqlalchemy.text("INSERT INTO log_check VALUES (:value, 'a')"), row
    )

    with pytest.raises(sqlalchemy.exc.IntegrityError) as error:
        await db_session.execute(sqlalchemy.text(insert), row)

    # Proves the error has the value, so the check below means something.
    assert _ROW_VALUE in "".join(traceback.format_exception(error.value))
    record = logging.LogRecord(
        "test",
        logging.ERROR,
        __file__,
        1,
        "query failed",
        None,
        (error.type, error.value, error.tb),
    )
    line = logging_module.JsonFormatter().format(record)
    assert _ROW_VALUE not in line
    exc_info = json.loads(line)["exc_info"]
    assert main_message in exc_info
    assert "IntegrityError" in exc_info
    assert "Traceback" in exc_info
