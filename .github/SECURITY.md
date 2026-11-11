# Security policy

Belladonna is Nightshade's PS5 Vulkan driver: Mesa RADV with the PS5 port, plus Nightshade's own fixes and diagnostics. This policy covers the changes made in this repository.

## Supported versions

The `nightshade` branch. The driver reaches users inside Nightshade's releases, so a fix ships with the next Nightshade release.

## Reporting a vulnerability

Please report it privately: open the **Security** tab of this repository and choose **Report a vulnerability**, or go straight to [the private report form](https://github.com/Oliv3rmoon/Belladonna/security/advisories/new). Please do not post publicly about something that could put other users at risk.

A useful report says which commit or Nightshade version you ran, what happened, how to make it happen again, and includes the logs if you have them.

Belladonna is maintained by one person. I read every report and aim to answer within a week.

## In scope

- Memory-safety and logic bugs in the code this repository adds or changes, for example ones a crafted shader or draw call can trigger.

## Out of scope

- Bugs in unmodified Mesa code. Report those to the Mesa project; tell me as well if they affect a Nightshade release.
- The console's firmware, and the methods used to run homebrew on a console. This project does not develop or distribute them.
