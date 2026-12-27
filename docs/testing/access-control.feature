# Manual tests for roles, permissions, custom roles and sign-in sessions.
#
# Start the app in test mode. The mock settings stop all real texts and emails.
#   AUTH_MODE=dev SMS_PROVIDER=mock EMAIL_PROVIDER=mock AI_ENABLED=false docker compose run --rm --build migrate
#   AUTH_MODE=dev SMS_PROVIDER=mock EMAIL_PROVIDER=mock AI_ENABLED=false SESSION_IDLE_MINUTES=15 docker compose up -d --build api worker web
# App: http://localhost:3000   Sign in with an email only (no password in test mode).
# Use a normal window for the owner and a private window for the second person.
# Use @example.com for new people. The add-member form refuses @...test addresses.

Feature: Built-in roles

  Background:
    Given I am signed in as "owner@radiance.test"
    And on Settings > Team I added "desk@example.com" with the role "Front desk"

  Scenario: The owner has full access
    When I open the left menu
    Then I see Today, Nurture, Messages, At-risk patients, Dormant patients, Reports and Settings
    And Settings > Team shows "Add team member" and "Your own roles"
    And Settings > Audit log shows "CSV" and "PDF report"

  Scenario: Front desk can do daily work with one patient at a time
    Given "desk@example.com" signs in in a private window
    Then the bottom of the menu shows "Front desk"
    And the cards on Today have their send, edit and skip buttons
    And Reports opens

  Scenario: Front desk cannot send to many patients
    Given "desk@example.com" is signed in
    When they open Today
    Then there is no "Send to everyone waiting" panel
    When they open Dormant patients
    Then there is no bulk send and no import button

  Scenario: Front desk cannot change the clinic
    Given "desk@example.com" is signed in
    Then Settings shows "Your role cannot change these settings. You can read them here."
    And Settings > Brand voice shows "Your role cannot change the brand voice."
    And Settings > Team has no "Add team member" button and no "Your own roles"
    And Settings > Audit log has no "CSV" and no "PDF report"

  Scenario: The server refuses, not only the screen
    Given "desk@example.com" is signed in
    When they open http://localhost:3000/api/audit/export.csv
    Then the page shows "Your role does not allow this"
    When they open http://localhost:3000/api/roles
    Then the page shows "Your role does not allow this"

Feature: Custom roles

  Background:
    Given I am signed in as "owner@radiance.test" on Settings > Team

  Scenario: Create a role and give it to a new person
    When I press "New role", type the name "Marketing" and tick "Send to many patients at once"
    Then "See patients, Today, Nurture and messages" is ticked and locked
    When I press "Save"
    And I add "marketing@example.com" with the role "Marketing"
    And "marketing@example.com" signs in in a private window
    Then they see the "Send to everyone waiting" panel on Today, if patients are waiting
    And the cards have no single send, edit or skip buttons
    And the menu has no Reports

  Scenario: A change to a role applies at once
    Given "marketing@example.com" is signed in with the role "Marketing"
    When the owner edits "Marketing", ticks "See reports" and saves
    And "marketing@example.com" reloads the page
    Then the menu shows Reports
    When the owner removes the tick again
    And "marketing@example.com" reloads the page
    Then the menu has no Reports

  Scenario: A role without patient access
    Given the owner created the role "Accounts" with only "See reports"
    And added "accounts@example.com" with that role
    When "accounts@example.com" signs in
    Then they land on Settings
    And the menu has no Today, Nurture, Messages or patient lists
    And http://localhost:3000/api/today shows "Your role does not allow this"

  Scenario: Move a person to another role
    Given "marketing@example.com" has the role "Marketing"
    When the owner changes their role to "Front desk"
    And they reload the page
    Then they have the Front desk access

  Scenario Outline: Role names are checked
    When I press "New role", type the name "<name>", tick one box and press "Save"
    Then I see "<message>"

    Examples:
      | name       | message                        |
      | Front desk | This role name is already used |
      | owner      | This role name is already used |
      | MARKETING  | This role name is already used |

  Scenario: A role needs at least one permission
    When I press "New role" and type a name but tick nothing
    Then the "Save" button is disabled

  Scenario: A role in use cannot be removed
    Given "marketing@example.com" has the role "Marketing"
    When I press "Remove" on the role "Marketing" and confirm
    Then I see "People still have this role. Give them another role first"
    When I give that person another role and press "Remove" on "Marketing" again
    Then the role is gone

  Scenario: Only owners manage the team, even with every box ticked
    Given I created a role with every box ticked
    When a person with that role signs in
    Then Settings > Team has no "Add team member" button and no "Your own roles"

  Scenario: Nobody can change or remove themself
    Then my own row on Settings > Team has no role list and no "Remove" button

  Scenario: Another clinic cannot see these roles
    Given I sign in at http://localhost:3000/admin/login as "admin@radiance.test"
    And I create a clinic with the owner "second-owner@example.com"
    When "second-owner@example.com" signs in to the app
    Then Settings > Team does not show the roles or people of Radiance

  Scenario: French screens
    When I press "FR" and open Settings > Team
    Then the role names "Owner" and "Front desk", the role form and the errors are in French

Feature: Do not contact permissions
  # There is no button for this on the screen yet, so use the browser console (F12).
  # Take a patient id from http://localhost:3000/api/at-risk

  Scenario: Front desk can set the mark but cannot lift it
    Given "desk@example.com" is signed in
    When they run in the console:
      """
      const u = '/api/patients/PATIENT_ID/suppression';
      (await fetch(u, {method:'POST', headers:{'content-type':'application/json'}, body:'{}'})).status
      """
    Then the result is 200
    When they run "(await fetch(u, {method:'DELETE'})).status"
    Then the result is 403
    When the owner runs the same DELETE line
    Then the result is 200

Feature: Activity log

  Scenario: The activity log needs patient access
    Given I am an owner on Settings > Team, making a new role
    When I tick only "See the activity log"
    Then "See patients, Today, Nurture and messages" is ticked too and cannot be removed

  Scenario: Sign-in, sign-out and role changes are recorded
    Given I created, edited and removed a role, added a person, and signed out and in again
    When I open Settings > Audit log
    Then "All actions" shows a line for each of these with the email of who did it

Feature: Sign-in sessions

  Scenario: Idle sign-out
    # Restart with SESSION_IDLE_MINUTES=2 for this scenario and the next one.
    Given I am signed in
    When I do not click, type or scroll for 3 minutes
    Then the screen goes to the sign-in page without any action from me

  Scenario: Use of the screen keeps me signed in
    Given SESSION_IDLE_MINUTES is 2 and I am signed in
    When I click or scroll about every 30 seconds for 5 minutes
    Then I am still signed in

  Scenario: Moving the mouse alone is not activity
    Given SESSION_IDLE_MINUTES is 2 and I am signed in
    When I only move the mouse for 3 minutes
    Then I am signed out

  Scenario: Maximum session life
    Given I am signed in
    When I run this in a terminal:
      """
      docker compose exec db psql -U retention -d retention -c "update retention.sessions set expires_at = now()"
      """
    And I reload the page
    Then I must sign in again

  Scenario: Sign out ends the session on the server
    Given I am signed in
    And in the browser tools (Application > Cookies) I copied the value of "retention_session"
    When I press "Sign out"
    And I put the cookie back with the copied value and open http://localhost:3000/api/me
    Then I see "Session is not valid"

  Scenario: Sign-out on one device leaves the other
    Given I am signed in as the same person in a normal window and a private window
    When I sign out in the private window
    Then the normal window still works

  Scenario: A removed person loses access at once
    Given "desk@example.com" is signed in in a private window
    When the owner removes them
    Then within 1 minute their screen goes to the sign-in page

Feature: Platform admin sessions

  Scenario: Admin sign-in and sign-out
    Given I am signed in at http://localhost:3000/admin as "admin@radiance.test"
    When I press "Sign out"
    Then http://localhost:3000/admin asks me to sign in again

  Scenario: Admin idle sign-out
    Given SESSION_IDLE_MINUTES is 2 and I am signed in as admin
    When I do nothing for 3 minutes
    Then the admin screen goes to its sign-in page

  Scenario: An admin who is writing a template stays signed in
    Given SESSION_IDLE_MINUTES is 2 and I am signed in as admin
    And I opened a clinic's message templates from its row
    When I type in a message for 3 minutes
    Then I am still signed in and can save it

Feature: Two-step sign-in (real Google accounts)
  # First do steps 1 and 2 in infra/README.md, "Two-step sign-in". Then start the app with the laptop command there.
  # Test mode (AUTH_MODE=dev) skips the second step.

  Scenario: First sign-in adds an authenticator app
    Given my Google email is a user of a clinic and has no authenticator for this app
    When I press "Sign in with Google" and choose my account
    Then I see a QR code, a key and a code field
    And http://localhost:3000/api/me shows "Not signed in" or "Session is not valid"
    When I scan the QR code and type the 6-digit code
    Then I am signed in

  Scenario: Later sign-ins ask only for the code
    Given I added my authenticator app before and I signed out
    When I sign in with Google
    Then I see a code field and no QR code
    When I type the current code
    Then I am signed in

  Scenario: A wrong code is refused
    Given I see the code field
    When I type "000000"
    Then I see "The code is not correct" and I am not signed in

  Scenario: A slow second step must start again
    Given I see the code field
    When I wait 6 minutes and then type a correct code
    Then I see "Sign in again"

  Scenario: A Google account without access stops at step one
    When I sign in with a Google account that nobody added
    Then I see that this email has no access
    And I see no QR code

  Scenario: Platform admin also needs the code
    When I sign in at http://localhost:3000/admin/login with an email in PLATFORM_ADMIN_EMAILS
    Then I must type a code before the admin screen opens

  Scenario: Lost phone
    Given I removed the user in Google Cloud Console > Identity Platform > Users
    When that person signs in again
    Then they see a new QR code
    And their clinic role did not change
