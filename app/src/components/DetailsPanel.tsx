import { useEffect, useId, useImperativeHandle, useRef, useState, type Ref } from "react";
import type { BlockDetail, NearestStation, ResalePrice } from "../types/contract";
import type { GetBlockDetail } from "../lib/data";
import { orderedUnits, RENTAL_FLAT_TYPES, SOLD_FLAT_TYPES } from "../lib/flat-types";
import { bandIndex, COLOR_SCALES, formatDistance, type ScaleMode } from "../lib/coloring";
import { lineChipColors } from "../lib/lines";
import { formatPrice } from "../lib/prices";
import { sheetBodyClass } from "../lib/sheet";
import { useColorMode } from "../store/color";
import { XIcon } from "lucide-react";
import { Drawer, DrawerClose, DrawerContent, DrawerTitle } from "./ui/drawer";
import { Sheet, SheetContent, SheetTitle } from "./ui/sheet";

// Shown beside the value the map is colored by. The shard mirrors the index, so the band
// matches the block's marker; on mobile the sheet covers the legend, so this is its key there.
function BandSwatch({ mode, value }: { mode: ScaleMode; value: number }) {
  const scale = COLOR_SCALES[mode];
  const band = scale.bands[bandIndex(scale, value)];
  return (
    <span
      role="img"
      aria-label={band.label}
      className="inline-block size-3 shrink-0 rounded-full"
      style={{ backgroundColor: band.color }}
    />
  );
}

// The chips follow the name, as on the station signs. The distances sit at the right end so
// they line up for comparing.
function NearestStations({
  stations,
  showBand,
  highlighted,
  onHighlight,
}: {
  stations: NearestStation[];
  showBand: boolean;
  highlighted: number | null;
  onHighlight?: (index: number | null) => void;
}) {
  const headingId = useId();
  return (
    <section className="text-sm">
      <h3 id={headingId} className="text-muted-foreground">
        Nearest MRT
      </h3>
      <ul aria-labelledby={headingId} className="space-y-1">
        {stations.map((station, i) => (
          <li key={station.id}>
            <button
              type="button"
              aria-pressed={i === highlighted}
              onClick={() => onHighlight?.(i === highlighted ? null : i)}
              // The negative margin keeps the text in line with the fields above.
              className={`-mx-2 flex w-[calc(100%+1rem)] cursor-pointer items-start justify-between gap-3 rounded-r-sm border-l-2 py-0.5 pr-2 pl-1.5 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none ${
                i === highlighted
                  ? "border-amber-600 bg-amber-50"
                  : "border-transparent hover:bg-muted/60"
              }`}
            >
              <span className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                {station.name}
                {station.codes.map((code) => (
                  <span
                    key={code}
                    className="rounded-sm px-1 text-[10px] leading-4 font-semibold"
                    style={lineChipColors(code)}
                  >
                    {code}
                  </span>
                ))}
                <span>· {station.exit}</span>
              </span>
              <span className="flex shrink-0 items-center gap-1.5 tabular-nums">
                {formatDistance(station.distance)}
                {/* The marker's band is the nearest station's, so only the first row gets it. */}
                {showBand &&
                  (i === 0 ? (
                    <BandSwatch mode="mrt" value={station.distance} />
                  ) : (
                    <span aria-hidden="true" className="inline-block size-3" />
                  ))}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

// Rental flats can't be resold, so only the Sold table gets `resale` and its columns.
function UnitsTable({
  title,
  units,
  resale,
}: {
  title: string;
  units: ReturnType<typeof orderedUnits>;
  resale?: Record<string, ResalePrice>;
}) {
  const headingId = useId();
  return (
    <section className="text-sm">
      <h3 id={headingId} className="text-base font-medium">
        {title}
      </h3>
      {/* Without prices the table is as wide as the first two columns (38% + 14%) of the one
          with them, so the units of both line up. */}
      <table
        aria-labelledby={headingId}
        className={`table-fixed text-right tabular-nums ${resale ? "w-full" : "w-[52%]"}`}
      >
        <colgroup>
          <col className={resale ? "w-[38%]" : "w-[calc(100%*38/52)]"} />
          <col className={resale ? "w-[14%]" : undefined} />
          {resale && (
            <>
              <col className="w-[19%]" />
              <col className="w-[15%]" />
              <col className="w-[14%]" />
            </>
          )}
        </colgroup>
        <thead className="text-xs text-muted-foreground">
          <tr className="[&>th]:py-1 [&>th]:font-normal">
            <th scope="col" className="text-left">
              Flat type
            </th>
            <th scope="col">Units</th>
            {resale && (
              <>
                <th scope="col">Resale</th>
                <th scope="col">$ psf</th>
                <th scope="col">Sales</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {units.map(({ key, label, count }) => {
            const sold = resale?.[key];
            const muted = sold ? "" : "text-muted-foreground";
            return (
              <tr key={key} className="[&>*]:py-0.5">
                <th scope="row" className="text-left font-normal">
                  {label}
                </th>
                <td>{count}</td>
                {resale && (
                  <>
                    <td className={sold ? "font-medium" : muted}>
                      {sold ? formatPrice(sold.price) : "–"}
                    </td>
                    <td className={muted}>{sold?.psf ?? "–"}</td>
                    <td className={muted}>{sold?.sales ?? 0}</td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {resale && (
        <p className="mt-1 text-xs text-muted-foreground">
          Median resale prices over the last 24 months
        </p>
      )}
    </section>
  );
}

interface HighlightProps {
  // The row whose station the map highlights, or null when the highlight is off.
  highlighted?: number | null;
  onHighlight?: (index: number | null) => void;
}

export function DetailsContent({
  detail,
  highlighted = null,
  onHighlight,
}: { detail: BlockDetail } & HighlightProps) {
  const mode = useColorMode((s) => s.mode);
  const sold = orderedUnits(detail.sold_units_by_type, SOLD_FLAT_TYPES);
  const rental = orderedUnits(detail.rental_units_by_type, RENTAL_FLAT_TYPES);
  return (
    <div className="space-y-4 p-4">
      <h2 className="border-b border-border pb-2 pr-8 text-lg font-semibold">
        {detail.blk_no} {detail.street_full} {detail.postal}
      </h2>
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <div>
          <dt className="text-muted-foreground">Town</dt>
          <dd>{detail.town}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Year completed</dt>
          <dd className="flex items-center gap-1.5">
            {detail.year_completed}
            {mode === "year" && <BandSwatch mode="year" value={detail.year_completed} />}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Floors</dt>
          <dd className="flex items-center gap-1.5">
            {detail.max_floor_lvl}
            {mode === "floors" && <BandSwatch mode="floors" value={detail.max_floor_lvl} />}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Total units</dt>
          <dd>{detail.total_dwelling_units}</dd>
        </div>
      </dl>
      <NearestStations
        stations={detail.nearest_stations}
        showBand={mode === "mrt"}
        highlighted={highlighted}
        onHighlight={onHighlight}
      />
      {sold.length > 0 && <UnitsTable title="Sold" units={sold} resale={detail.resale_by_type} />}
      {rental.length > 0 && <UnitsTable title="Rental" units={rental} />}
    </div>
  );
}

export function useBlockDetail(
  id: string,
  town: string,
  getBlockDetail: GetBlockDetail,
): { status: "loading" | "ready" | "empty"; detail?: BlockDetail } {
  const [state, setState] = useState<{
    status: "loading" | "ready" | "empty";
    detail?: BlockDetail;
  }>({
    status: "loading",
  });

  useEffect(() => {
    let alive = true;
    setState({ status: "loading" });
    getBlockDetail(id, town)
      .then((detail) => {
        if (!alive) return;
        setState(detail ? { status: "ready", detail } : { status: "empty" });
      })
      .catch(() => alive && setState({ status: "empty" }));
    return () => {
      alive = false;
    };
  }, [id, town, getBlockDetail]);

  return state;
}

function Skeleton() {
  return (
    <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading block details">
      <div className="h-6 w-3/4 animate-pulse rounded bg-muted" />
      <div className="h-4 w-1/2 animate-pulse rounded bg-muted" />
      <div className="h-24 w-full animate-pulse rounded bg-muted" />
    </div>
  );
}

function Body({
  id,
  town,
  getBlockDetail,
  ...highlight
}: {
  id: string;
  town: string;
  getBlockDetail: GetBlockDetail;
} & HighlightProps) {
  const { status, detail } = useBlockDetail(id, town, getBlockDetail);
  if (status === "loading") return <Skeleton />;
  if (status === "empty" || !detail)
    return <div className="p-4 text-muted-foreground">Details unavailable.</div>;
  return <DetailsContent detail={detail} {...highlight} />;
}

interface PanelProps extends HighlightProps {
  selectedId: string;
  selectedTown: string;
  getBlockDetail: GetBlockDetail;
  isDesktop: boolean;
  snapPoints: (string | number)[];
  activeSnap: string | number | null;
  onSnapChange: (snap: string | number | null) => void;
  // Controlled so a map tap can start the close animation before the selection clears.
  // Set false to animate out; onClose fires once done.
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onClose: () => void;
  // Desktop: Escape closes the filter panel too, so the two desktop panels dismiss alike.
  onEscape?: () => void;
  ref?: Ref<DetailsPanelHandle>;
}

export interface DetailsPanelHandle {
  close: () => void;
}

export function DetailsPanel(props: PanelProps) {
  const { isDesktop, onOpenChange } = props;
  // Vaul skips its close callbacks when a snap-point drawer is closed via the `open` prop,
  // so onClose would never run. A parent-initiated mobile close clicks DrawerClose instead.
  const drawerCloseRef = useRef<HTMLButtonElement>(null);
  // Vaul fires onAnimationEnd from an uncancelled 500 ms timer holding the closing render's
  // props, so only a ref can tell whether a quick block pick has reopened the sheet since.
  const openRef = useRef(props.open);
  useEffect(() => {
    openRef.current = props.open;
  }, [props.open]);
  useImperativeHandle(
    props.ref,
    () => ({
      close: () => {
        if (isDesktop) onOpenChange(false);
        else drawerCloseRef.current?.click();
      },
    }),
    [isDesktop, onOpenChange],
  );
  const body = (
    <Body
      id={props.selectedId}
      town={props.selectedTown}
      getBlockDetail={props.getBlockDetail}
      highlighted={props.highlighted}
      onHighlight={props.onHighlight}
    />
  );

  if (props.isDesktop) {
    // Non-modal so the map stays interactive: no focus trap, scroll lock, or overlay.
    return (
      <Sheet open={props.open} modal={false} onOpenChange={props.onOpenChange}>
        <SheetContent
          onOpenAutoFocus={(e) => e.preventDefault()}
          onInteractOutside={(e) => e.preventDefault()}
          onEscapeKeyDown={() => props.onEscape?.()}
          onAnimationEnd={(e) => {
            if (e.target === e.currentTarget && !props.open) props.onClose();
          }}
        >
          <SheetTitle className="sr-only">Block details</SheetTitle>
          <div className="min-h-0 flex-1 overflow-y-auto">{body}</div>
        </SheetContent>
      </Sheet>
    );
  }

  const fullyOpen = props.activeSnap === props.snapPoints[props.snapPoints.length - 1];

  return (
    <Drawer
      open={props.open}
      modal={false}
      snapPoints={props.snapPoints}
      activeSnapPoint={props.activeSnap}
      setActiveSnapPoint={props.onSnapChange}
      onOpenChange={props.onOpenChange}
      // Otherwise Vaul re-fits the sheet around the search box's keyboard, breaking its layout.
      repositionInputs={false}
      onAnimationEnd={(isOpen) => {
        if (!isOpen && !openRef.current) props.onClose();
      }}
    >
      {/* The snap points set the height, so lift the stock drawer's max-h/mt cap. */}
      <DrawerContent className="h-dvh data-[vaul-drawer-direction=bottom]:mt-0 data-[vaul-drawer-direction=bottom]:max-h-none">
        <DrawerTitle className="sr-only">Block details</DrawerTitle>
        <DrawerClose
          ref={drawerCloseRef}
          aria-label="Close"
          className="text-muted-foreground absolute right-2 top-2 z-10 p-2 leading-none"
        >
          <XIcon className="size-4" />
        </DrawerClose>
        <div className={`min-h-0 flex-1 ${sheetBodyClass(fullyOpen)}`}>{body}</div>
      </DrawerContent>
    </Drawer>
  );
}
