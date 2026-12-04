# Bociek 0.10.0b33 — własne komendy

W Home Assistant 2026.12.0 otwórz panel **Bociek → Własne komendy** jako
administrator. Wybierz **Dodaj komendę**, wpisz po jednym wariancie frazy
w wierszu, wybierz encję i akcję, a następnie zapisz. Możesz ograniczyć
komendę do pomieszczenia, w którym słucha satelita, lub dodać potwierdzenie.

Przykład dla lampy nad stołem: „Czas na kolację” i „Światło do kolacji”.
Obie frazy mogą ustawić jej jasność na 35 procent. Podgląd w panelu pokaże,
jaka akcja zostanie wykonana. Frazy dopasowywane są w całości. Wielkość liter,
polskie znaki i końcowa interpunkcja nie wpływają na dopasowanie. Zapisana
własna fraza ma pierwszeństwo przed standardowym poleceniem w jej zakresie.

Do wyboru dostępne są m.in. włączanie i wyłączanie urządzeń, jasność świateł,
otwieranie i zamykanie osłon oraz uruchamianie scen, skryptów, automatyzacji
i przycisków. Encja musi być udostępniona Assist. Rutyny wymagają
potwierdzenia, a automatyzacje sprawdzają własne warunki. Kilka czynności
możesz powiązać z jedną frazą przez skrypt Home Assistant.

## Aktualizacja i kopia zapasowa

Polecenia są zapisywane w danych Home Assistant. Przy ręcznej aktualizacji
podmień folder `custom_components/polish_context_voice` i zrestartuj HA.
Przy przenoszeniu instalacji użyj kopii zapasowej zawierającej konfigurację
Home Assistant. Dane komend znajdują się w
`/config/.storage/polish_context_voice.commands`.

## Próby

| Próba | Oczekiwany wynik |
| --- | --- |
| Zapisz dwie frazy dla tej samej lampy. Użyj „Sprawdź” w edytorze. | Podgląd pokazuje encję i akcję. Stan lampy pozostaje bez zmian. |
| Wypowiedz oba zapisane warianty. | Oba sterują tą samą encją. |
| Dodaj zakres pomieszczenia i powiedz frazę do satelity w innym pokoju. | Własna komenda działa tylko z wybranego pokoju. |
| Zapisz frazę dla testowej sceny lub automatyzacji. Powiedz „Nie” na pytanie o zgodę, potem spróbuj ponownie z „Tak”. | Scena lub automatyzacja uruchamia się dopiero po potwierdzeniu. |
| Zrestartuj HA i zmień w HA identyfikator encji zapisanej komendy. | Komenda jest nadal widoczna i wskazuje tę samą encję. |
| Wyłącz regułę w panelu, a potem ją włącz. | Warianty odzyskują działanie z dotychczasowymi ustawieniami. |
| Cofnij udostępnienie encji w Assist. | Bociek nie wywołuje zapisanej akcji. |

[Zmiany od poprzedniego publicznego wydania](../CHANGELOG.md).
