# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting
("Security" tab, "Report a vulnerability") or write to digilabtec.hd@gmail.com.
You will get an answer within 7 days.

## Scope

The app talks to printers on the local network and over USB, and runs some tasks with
administrator rights through polkit. Relevant reports include:

- credentials (Wi-Fi passwords, the printer's admin password) sent in clear text or stored;
- commands or file paths built from data that the printer or the network controls;
- privilege escalation through the polkit actions or the external programs it calls;
- personal data (serial number, addresses) written to logs or exported files.

## Known limitations

- SNMP v1 with the community "public" is used for read-only status, as printers ship.
- The printer's Web Config uses a self-signed certificate.
