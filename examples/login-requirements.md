# Example requirements: login (public practice site)

Application URL: https://the-internet.herokuapp.com
The site publishes its own practice account on the login page.

1. A user with valid credentials ({{username}} / {{password}}) signs in at /login and sees
   "You logged into a secure area!".
2. A wrong password shows "Your password is invalid!" and the user stays on the login page.
3. A signed-in user can log out and sees "You logged out of the secure area!".
4. The /secure page cannot be opened without signing in.
