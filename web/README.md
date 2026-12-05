# Participant web page

Plain HTML and JavaScript, no build step, so anyone can change it and a contractor can
replace it. Entry URL from the Qualtrics redirect: `index.html?pid=<id>&ref=<ResponseID>`.
Set the API address in `public/config.js`.

Screens: Start → brief with 5-minute prep timer → call (timer, end call) → confirm
outcome → redirect back to Qualtrics. The call screen joins the LiveKit room with the token from `call/start` (`vendor/` holds the LiveKit browser library).
