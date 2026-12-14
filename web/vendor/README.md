# Вендорная копия `@desops/ui-kit`

`desops-ui-kit/` — копия ui-kit лаборатории, подключённая зависимостью `"@desops/ui-kit": "file:./vendor/desops-ui-kit"`.
Руками копию не правят: её меняет только скрипт синхронизации.

## Происхождение

- Источник: DesOps-репозиторий авторов, `core/desops/ui-kit`.
- Коммит: `7d4f9f000` от 2026-10-28; незакоммиченных правок в каталоге источника на момент копирования не было.
- Копируются: `components`, `hooks`, `lib`, `index.ts`, `globals.css`, `tailwind-theme.ts`, `tailwind.config.ts`,
  `package.json`. Пропускаются `node_modules`, `package-lock.json`, `*.test.*`, `__tests__`.
- `globals.css` и `tailwind.config.ts` лежат ради происхождения и не подключаются: тема Tailwind 4 живёт в `@theme`
  файла `web/src/styles/tokens.css`.

## Обновление

Из корня репозитория:

```bash
npm --prefix web run sync-kit -- <путь к исходнику>
npm --prefix web ci
```

Скрипт пишет во временный каталог рядом и заменяет копию, только когда пришли все элементы списка; иначе выходит с
кодом 1 (`kit_entry_missing:<имя>`), прежняя копия не тронута. Замена — два переименования: прежняя копия уходит в
`desops-ui-kit.old`, временный каталог встаёт на её место. Если второе не удалось, прежняя копия возвращается на место,
временный каталог убирается, скрипт выходит с кодом 1. Замена убирает `desops-ui-kit/node_modules`, поэтому после неё
нужен `npm --prefix web ci`. После обновления — поменять коммит и дату выше, затем `uv run bulat sbom --write`.

## Компоненты (D2)

Импорт — только поштучный: `@desops/ui-kit/components/<имя>`; из корня пакета нельзя (гейт `imports.test.ts`).

Используются:

- `Button`;
- `Card`, `CardHeader`, `CardTitle`, `CardContent`;
- `Input`;
- `Label`;
- `Dialog` и его части;
- `Alert` и его части;
- `cn` (`lib/utils`).

Не используются:

- `DataTable` (`data-table`, тянет MUI);
- `MaterialThemeProvider` (`material-theme-provider`);
- `ThemeProvider` (`theme-provider`);
- `ThemeToggle` (`theme-toggle`);
- `MorphingCard` (`morphing-card`) и хуки `hooks/` — в плане 5 не нужны.

Классы движения копии (`animate-*`, `duration-*`, `transition-*`) в Булате гасит `src/styles/motion.css` (motion 2 из
`DESIGN.md`): правило вне слоя оставляет переход только смене цвета и снимает анимации. Копию ради этого не правят.

Зависимости ui-kit (MUI, emotion и прочие) ставятся вместе с копией и честно попадают в SBOM, хотя кабина их не
импортирует.
