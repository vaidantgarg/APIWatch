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

## Review questions for contributors

| First edition chapter | Question to answer in review |
| --- | --- |
| 1. Clean Code | What observable behavior should survive the edit? Which local change makes that behavior easier to maintain? |
| 2. Meaningful Names | Can the caller distinguish a token from a digest, an expiry from a duration, and a URL from a path? |
| 3. Functions | Does each function coordinate one workflow or perform one step at a consistent level of detail? |
| 4. Comments | Does the comment explain a constraint that names and types cannot convey? Remove obsolete explanations. |
| 5. Formatting | Can a reader follow related definitions in execution order using the surrounding file's conventions? |
| 6. Objects and Data Structures | Which object owns each invariant? Check which fields can cross the API boundary. |
| 7. Error Handling | Trace rejection, rollback, retry and user feedback. Keep sensitive values out of diagnostics. |
| 8. Boundaries | Where does untrusted JSON, SQL, SMTP or HTTP become application data? Exercise the boundary with controlled inputs. |
| 9. Unit Tests | Would a regression fail a repeatable test? Include a failure and the relevant boundary condition. |
| 10. Classes | What changes force this class or component to change? Split responsibilities that evolve independently. |

Record evidence for applicable questions and explain exceptions. See [review notes](CODE_REVIEW.md) for examples.
