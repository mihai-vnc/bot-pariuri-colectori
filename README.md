# bot-pariuri-colectori

Doar colectarea: istoric, program, rezultate (Flashscore) și cote (Superbet, Pinnacle, Unibet, NetBet), din pagini publice citite ca un vizitator normal,
scrisă în baza de date Supabase a proiectului. Repo public pentru minute GitHub Actions nelimitate.
Modelul, strategia și biletele sunt în alt repo, privat.

- Programat singur („Colectarea săptămânii”): vineri 19:00 (program + cote), sâmbătă/duminică 10:30 (cote proaspete), luni și miercuri 09:00 (rezultate), ora României.
- Rulare manuală: Actions → „Colectare istoric” → Run workflow (ligi, sezoane, limită).
- Secrete necesare (Settings → Secrets → Actions): `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.
- Colectarea e reluabilă: meciurile deja salvate se sar.
