import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";

export type TableColumn = {
  key: string; label: string; numeric?: boolean;
  header?: ReactNode;
};
export type TableRow = Record<string, ReactNode>;

// Density 7: table text 13 px and 32 px rows are set here once; numeric columns are mono, tabular, right-aligned.
const NUMERIC = "text-right font-mono tabular-nums";

// A column's header, when given, stands inside its th under the label; aria-label on the th keeps the column name equal
// to label, so the nested control is not part of the name.
// rowKeys, when given, are the stable keys of the rows (one per row); without them a row is known by its place.
// details, when given, runs parallel to rows: a non-null entry opens a second row right under its data row, one cell
// across all the columns (an inline form, for one).
export function Table({ columns, rows, caption, rowKeys, details, minWidth }: {
  columns: TableColumn[]; rows: TableRow[]; caption?: string; rowKeys?: readonly string[];
  details?: readonly (ReactNode | null)[];
  minWidth?: string;
}) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const [scrollMore, setScrollMore] = useState(false);

  useEffect(() => {
    const wrapper = wrapperRef.current;
    if (!wrapper) return;

    const updateScrollMore = () => {
      setScrollMore(wrapper.scrollLeft + wrapper.clientWidth < wrapper.scrollWidth - 1);
    };
    updateScrollMore();
    wrapper.addEventListener("scroll", updateScrollMore);

    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(updateScrollMore) : null;
    if (observer) {
      observer.observe(wrapper);
      // Content can widen without changing the scroll viewport's size.
      if (wrapper.firstElementChild) observer.observe(wrapper.firstElementChild);
    } else {
      window.addEventListener("resize", updateScrollMore);
    }

    return () => {
      wrapper.removeEventListener("scroll", updateScrollMore);
      if (observer) observer.disconnect();
      else window.removeEventListener("resize", updateScrollMore);
    };
  }, []);

  return (
    <div
      ref={wrapperRef}
      data-scroll-more={scrollMore ? "true" : "false"}
      className="overflow-x-auto data-[scroll-more=true]:[mask-image:linear-gradient(to_right,black_calc(100%-1.5rem),transparent)] print:[mask-image:none]"
    >
      <table className={`w-full border-collapse text-dense text-text-primary${minWidth ? ` ${minWidth}` : ""}`}>
        {caption !== undefined && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr className="h-8 border-b border-surface-variant">
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                aria-label={column.header === undefined ? undefined : column.label}
                className={`px-2 font-medium text-text-secondary ${column.numeric ? NUMERIC : "text-left"}`}
              >
                {column.label}
                {column.header !== undefined && <div className="mt-1 font-normal">{column.header}</div>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => {
            const key = rowKeys?.[index] ?? index;
            const detail = details?.[index] ?? null;
            return (
              <Fragment key={key}>
                <tr className="h-8 border-b border-surface-variant last:border-b-0">
                  {columns.map((column) => (
                    <td key={column.key} className={`px-2 ${column.numeric ? NUMERIC : "text-left"}`}>
                      {row[column.key]}
                    </td>
                  ))}
                </tr>
                {detail !== null && (
                  <tr key={`${key}:detail`} className="border-b border-surface-variant last:border-b-0">
                    <td colSpan={columns.length} className="px-2 py-2 text-left">{detail}</td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
