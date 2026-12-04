# Historia wersji Boćka

## 0.10.0b33 — publiczne wydanie testowe

- W panelu Boćka można tworzyć, zmieniać, wyłączać i usuwać własne komendy.
  Jedna akcja może mieć kilka fraz. Komenda może działać w całym domu
  lub z satelitów w wybranym pomieszczeniu.
- Podgląd pokazuje plan i ewentualne potwierdzenie przed zapisaniem.
  Bociek sprawdza uprawnienia i udostępnienie encji przy wykonaniu komendy.
- Zapis w danych HA zachowuje komendy po aktualizacji. Zmiana identyfikatora
  encji w HA zachowuje powiązanie, jeśli wpis encji w rejestrze nadal istnieje.

Zmiany od poprzedniego publicznego wydania obejmują też:

- Zgodność minutników z Assist w Home Assistant 2026.12.
- Kiosk Satellite. Włączanie i wyłączanie ekranu, jasność, zmiana pulpitu,
  kalendarz i jego widoki oraz widok odtwarzania.
- Sprzątanie zmapowanego pokoju, sprawdzanie stanu robota, pauzę,
  wznawianie, zatrzymanie i powrót do bazy. Zachowano domyślny program
  Dreame i MOVA.
- Barwę i temperaturę bieli światła, nachylenie lameli, zmianę źródła
  odtwarzacza oraz pytania o dostępne wejścia.
- Tryby ogrzewania, presety termostatu, sterowanie wilgotnością oraz
  odczyt i zmianę nastawy ciepłej wody.
- Uruchamianie wybranych scen, skryptów, automatyzacji i przycisków
  po potwierdzeniu.

[Instrukcja i próby](deployment/TESTY-0.10.0b33.md).

## 0.10.0b30 — publiczne wydanie testowe

- Bociek mówi „Nie rozumiem.”, gdy nie rozpozna polecenia.
- Gdy urządzenie jest niedostępne albo wywołanie akcji się nie powiedzie,
  Bociek mówi „Nie mogę ci z tym pomóc.” Przy częściowym wykonaniu mówi o tym wprost.
- Repozytorium zawiera metadane dla Marketplace w Home Assistant 2026.11,
  instrukcję instalacji i licencję MIT.

## Wcześniej

- **Seria 0.10** rozwinęła sterowanie światłami, odmianę polskich nazw,
  panel konfiguracji, muzykę, obsługę odkurzacza i lokalną diagnostykę.
- **0.9.0** rozwinęła kalendarze, prognozę pogody i krótkie polecenia muzyczne.
- **0.1–0.8** wprowadziły lokalne sterowanie pokojami, minutniki, tryb cichy,
  listy zakupów i kreator świateł.

Pierwsze wersje zachowały się jako migawki instalatorów. Pochodzenie tego
drzewa kodu zapisano w `SOURCE_SNAPSHOT.json`.
