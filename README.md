# Nuvola Madisoft per Home Assistant

Integrazione **non ufficiale** per [Home Assistant](https://www.home-assistant.io/) che legge dal portale
famiglie **Nuvola** (Madisoft) i dati degli studenti: voti, compiti, assenze, avvisi, pagamenti.

> Progetto indipendente, non affiliato né approvato da Madisoft. Usa lo stesso accesso del sito web
> con le tue credenziali: se Nuvola cambia il portale, l'integrazione può smettere di funzionare.

## Funzioni

- Accesso con **username e password** Nuvola (login web tramite Keycloak).
- **Da 1 a 5 studenti** per account; un dispositivo per ogni studente.
- Sensori per studente: media, ultimo voto, numero voti, assenze, assenze non giustificate, ritardi,
  uscite anticipate, note, notifiche non lette, compiti di oggi e dei prossimi giorni, eventi/avvisi,
  pagamenti da pagare.
- Un sensore binario "compiti presenti oggi" e un calendario "scadenze e compiti".
- Gli studenti scelti si possono cambiare in seguito dalle opzioni dell'integrazione.

## Installazione

### Con HACS (repository personalizzato)

1. HACS → menu a tre puntini → **Repository personalizzati**.
2. Aggiungi `https://github.com/Manu-Nat/ha-nuvola-madisoft` come categoria **Integrazione**.
3. Cerca **Nuvola Madisoft**, scarica e riavvia Home Assistant.

### Manuale

Copia la cartella `custom_components/nuvola` in `/config/custom_components/nuvola` e riavvia.

## Configurazione

**Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Nuvola Madisoft**, poi inserisci
username e password. Se l'account ha più studenti, scegli quali aggiungere.

### Compiti, bacheche e lezioni

- **Compiti**. L'orizzonte si può impostare da 14 a 90 giorni nelle opzioni (predefinito 14). Il calendario Scadenze e compiti mantiene il proprio identificativo. Il sensore Compiti prossima consegna raggruppa i compiti della prima data futura con consegne.
- **Bacheche**. Il dispositivo Famiglia mostra documenti, non letti e adesioni con scadenza. Il registro può indicare che un'adesione è richiesta senza indicare se è già stata espressa. Le entità evento Novità segnalano le nuove voci rilevate dopo il primo aggiornamento.
- **Lezioni**. Lezioni di oggi e Lezioni recenti leggono il registro degli argomenti, con data, materia e orario quando riportati da Nuvola. Per conoscere in anticipo le materie serve l'orario ufficiale della classe.
- **Accesso**. Si usa il login dell'app con rinnovo della sessione quando disponibile, con il login web come alternativa. Se le credenziali vengono rifiutate, Home Assistant può chiedere di reinserirle.

Queste funzioni riprendono codice con licenza MIT da [Home-Assistant-Nuvola di andker87](https://github.com/andker87/Home-Assistant-Nuvola/tree/v0.8.1).

## Limiti noti

- Non è supportata la verifica a due passaggi (OTP) né l'accesso con SPID.
- Quando Nuvola ti chiede di **cambiare la password** (scadenza periodica) l'accesso si interrompe:
  cambiala sul sito e aggiornala nell'integrazione.
- I sensori "Media" e "Ultimo voto" sono `unknown` finché non ci sono voti nel periodo corrente.

## Diagnostica API protetta (facoltativa)

La diagnostica introdotta nel fork `EnrCol` funziona esclusivamente con il logger
`custom_components.nuvola.api` impostato su `DEBUG`. A livello di log normale
non cambia il comportamento dell'integrazione.

Per ogni endpoint **già interrogato** dall'integrazione, la diagnostica indica
soltanto la categoria della richiesta, il codice HTTP, il tipo di struttura JSON
e quali **nomi di campo prestabiliti nel codice** sono presenti, nulli o vuoti.
Eventuali altri nomi di campo non sono registrati: è riportato solo il loro numero.
Non vengono registrati identificativi, nomi degli studenti, date delle richieste,
credenziali, token, URL completi, corpi di risposta, descrizioni o allegati.

La diagnostica non esegue richieste aggiuntive. In particolare, gli argomenti
delle lezioni (`get_lessons`) non saranno osservabili finché il coordinatore
non utilizzerà quel metodo in una modifica successiva.

## Risoluzione dei problemi

Se il login fallisce, il messaggio indica il passo che si è interrotto.
Per attivare **soltanto la diagnostica API** in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.nuvola.api: debug
```

La diagnostica aggiunta registra solo struttura e disponibilità delle risposte.
**Altri messaggi di login preesistenti** possono contenere informazioni del portale:
controlla sempre i log prima di condividerli. Disattiva il livello `DEBUG`
quando hai terminato le verifiche.

## Privacy

Le credenziali restano nella configurazione locale di Home Assistant. I dati degli studenti
(nomi, voti, pagamenti) sono dati personali di minorenni: non condividere screenshot o log senza
averli oscurati.
