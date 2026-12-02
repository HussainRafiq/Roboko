Feature: Login on the public practice site (https://the-internet.herokuapp.com)

  # Every step is a keyword, so this runs with no AI.
  Scenario Outline: Login with <case>
    Given I open "/login"
    When I type "<user>" into textbox "Username"
    And I type "<pw>" into textbox "Password"
    And I click button "Login"
    Then I see "<message>"

    Examples:
      | case             | user     | pw                   | message                        |
      | valid details    | tomsmith | SuperSecretPassword! | You logged into a secure area! |
      | a wrong password | tomsmith | nope                 | Your password is invalid!      |
