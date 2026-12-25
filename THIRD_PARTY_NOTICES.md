# Third-party software notices

The [MIT License](LICENSE) applies to OpenSource Radar's original project
source. The project uses independently licensed third-party packages installed
through npm and pip. Those packages and their assets are not relicensed under
Radar's license.

## Frontend

Runtime packages recorded in [frontend/package-lock.json](frontend/package-lock.json)
at the time of the open-source release:

| Package | Version | License |
| --- | --- | --- |
| [React](https://github.com/react/react/blob/v19.3.1/LICENSE) | 19.3.1 | MIT |
| [React DOM](https://github.com/react/react/blob/v19.3.1/LICENSE) | 19.3.1 | MIT |
| [Scheduler](https://github.com/react/react/blob/v19.3.1/LICENSE) | 0.28.0 | MIT |
| [Lucide React](https://github.com/lucide-icons/lucide/blob/0.511.0/LICENSE) | 0.511.0 | ISC; portions derived from Feather (MIT) |

Development and build dependencies, including Vite, Tailwind CSS, testing
libraries and their transitive dependencies, are declared in
[frontend/package.json](frontend/package.json) and the lockfile. Their installed
LICENSE/NOTICE files and any required attributions must be retained when
redistributing those components or resulting artifacts.

React, React DOM and Scheduler are copyright Meta Platforms, Inc. and affiliates.
Portions of Lucide are copyright Cole Bemis 2013–2022 (Feather); other portions
are copyright Lucide Contributors 2022. Refer to the upstream license files
linked above for the corresponding permission notices and disclaimers.

## Backend

Python dependencies are declared in [backend/requirements.txt](backend/requirements.txt).
Because the requirements are not yet version-pinned, the exact resolved
versions and their transitive licenses depend on the installation. Review the
license metadata and LICENSE/NOTICE files of the actual packages used before
redistributing a backend bundle or container. The original package licenses and
notices continue to apply.

Third-party services (GitHub, Google, Gemini, Supabase, Resend, Vercel and Render)
remain subject to their own terms and privacy policies. Their logos, trademarks
and services are not licensed by Radar's MIT license.
