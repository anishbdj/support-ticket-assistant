# SOP-01 — Password reset and account lockout

Applies to: all employees on Microsoft Entra ID (Azure AD).

## When to use this SOP
- User forgot their password, or their account is locked after too many wrong attempts.
- User sees "Your account has been locked" or "password expired" at sign-in.

## Steps
1. Confirm the user's identity: full name, employee ID, and manager name. Never reset a password on a first-name-only request.
2. Open the Entra ID admin portal and search for the user by employee ID, not by display name alone.
3. If the account is locked, unlock it first, then reset the password.
4. Reset the password and tick "require password change at next sign-in".
5. Share the temporary password only over a verified channel — never in a ticket comment visible to others.
6. Ask the user to sign in, change the password, and confirm they can open Outlook and Teams.
7. If sign-in still fails after a reset, check whether multi-factor authentication (MFA) is blocked, and raise to the identity team — do not keep resetting.

## Do not
- Do not reuse the same temporary password for two users.
- Do not disable MFA to "fix" a sign-in problem.

## Close the ticket when
- The user confirms they signed in with their new password.
