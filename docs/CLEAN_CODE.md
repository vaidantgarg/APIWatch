# Clean Code in APIWatch

Reading reference. Robert C. Martin, *Clean Code: A Handbook of Agile Software Craftsmanship*, first edition, Prentice Hall, ISBN 9780132350884. The chapter numbers below refer to the first edition. [Publisher listing and table of contents](https://www.informit.com/store/clean-code-a-handbook-of-agile-software-craftsmanship-9780132350884)

## Principles to apply in each module

| Reading | How we use it |
| --- | --- |
| Chapter 2, Meaningful Names | Use names that explain a value's role. In the email queue, `recipient_address` identifies who receives the alert, and `notification` names the row that records delivery attempts. |
| Chapter 3, Functions | Give each function a name that describes one responsibility. `build_incident_email()` creates the message. `deliver_next()` coordinates the pending delivery and records the result. |
| Chapter 7, Error Handling | Keep the retry decision where delivery state is updated. The queue records a failed attempt and either schedules another attempt or marks the notification failed. |
| Chapter 9, Unit Tests | Verify behavior through a controlled dependency. The email delivery test uses a fake sender and checks the recipient, message content, stable retry ID, delivery status, and retry limit. |

## Worked example from email notification delivery

Start in [backend/notifications.py](../backend/notifications.py). Read `deliver_next()` as a sequence: select one pending email, increment its attempt count, send the message, then record the outcome. Inspect `build_incident_email()` to see how the subject, recipient, and Message-ID are chosen. An opening alert and its recovery alert have different IDs. Retries of an individual alert reuse that alert's ID.

Run the worker tests from the repository root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_worker.py -q -W error
```

In [tests/test_worker.py](../tests/test_worker.py), follow the opening alert through a successful delivery and the recovery alert through its initial attempt and three retries. As a review exercise, explain why the queue needs an attempt counter even though the message ID stays the same.

## Review checklist

- Identify one behavior and the tests that protect it.
- Use domain terms that a teammate can follow from the caller.
- Separate responsibilities when that makes the execution flow easier to explain.
- Run the same behavioral checks before and after, then describe the result in the module's PR.
