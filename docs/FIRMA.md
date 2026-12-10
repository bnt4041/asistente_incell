# Firma de código (Windows)

El exe y el instalador de Windows se firman con **SignPath Foundation**, que ofrece firma gratuita a proyectos de
código abierto. Certificado emitido por SignPath Foundation; firma realizada por SignPath.io.

## Política de firma
- Solo se firman binarios compilados por el flujo `.github/workflows/release.yml` en los servidores de GitHub, a partir
  del código de este repositorio en una etiqueta `v*`. Nunca se firma nada compilado a mano.
- El proyecto no incluye malware ni software no deseado. No se recoge información personal sin consentimiento.
- Roles: autor y aprobador de las firmas: el titular del repositorio (bnt4041).
- Privacidad: ver <https://dash.pirueta.online/privacidad>.

## Alta (una vez, la hace la persona titular)
1. Publicar una licencia de código abierto aprobada por la OSI en el repositorio (p. ej. Apache-2.0 en `LICENSE`).
2. Solicitar el alta en <https://signpath.org/apply> con la URL del repositorio.
3. Con el proyecto aprobado, en SignPath crear: proyecto `asistente_incell`, política `release-signing` y asociar el
   repositorio de GitHub (instalar la app «SignPath» en el repo).
4. En GitHub → Settings → Secrets and variables → Actions: variable `SIGNPATH_ORGANIZATION_ID` y secreto `SIGNPATH_API_TOKEN`.
5. `git tag v0.5.9 && git push --tags`: el flujo compila, firma y publica el release.

Mientras no haya alta, el flujo funciona igual pero publica los binarios sin firmar.
