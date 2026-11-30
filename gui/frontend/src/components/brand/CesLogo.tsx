/**
 * The CES route mark: a task's path from an edge device (small node) through
 * an Edge server (medium node) to a Cloud server (orange ring).
 *
 * Colours come from the design tokens, so the mark follows the active theme.
 * Use `variant="tile"` for app icons and favicons (light mark on navy).
 */
interface CesMarkProps {
    size?: number;
    /** Accessible name. Omit when the mark sits next to the visible word "CES". */
    title?: string;
    variant?: 'theme' | 'tile';
    className?: string;
}

export function CesMark({ size = 28, title, variant = 'theme', className }: CesMarkProps) {
    const tile = variant === 'tile';
    const ink = tile ? '#FFFFFF' : 'var(--ink)';
    const ringFill = tile ? 'var(--brand-navy)' : 'var(--surface)';
    const ring = tile ? 'var(--brand-orange-bright)' : 'var(--accent-deep)';
    const a11y = title
        ? { role: 'img' as const, 'aria-label': title }
        : { 'aria-hidden': true as const };

    return (
        <svg width={size} height={size} viewBox="0 0 120 120" className={className} {...a11y}>
            {tile && <rect width="120" height="120" rx="28" fill="var(--brand-navy)" />}
            <polyline
                points={tile ? '30,86 54,64 86,36' : '22,90 52,64 92,32'}
                fill="none"
                stroke={ink}
                strokeWidth={tile ? 7 : 9}
                strokeLinecap="round"
                strokeLinejoin="round"
            />
            <circle cx={tile ? 30 : 22} cy={tile ? 86 : 90} r={tile ? 7 : 10} fill={ink} />
            <circle cx={tile ? 54 : 52} cy={tile ? 64 : 64} r={tile ? 9.5 : 13} fill={ink} />
            <circle cx={tile ? 86 : 92} cy={tile ? 36 : 32} r={tile ? 13 : 17} fill={ringFill} stroke={ring} strokeWidth={tile ? 7 : 9} />
        </svg>
    );
}

interface CesLogoProps {
    size?: number;
    showTagline?: boolean;
}

/** Mark plus the "CES" wordmark, with an optional tagline. */
export default function CesLogo({ size = 30, showTagline = false }: CesLogoProps) {
    return (
        <span className="inline-flex items-center gap-2.5">
            <CesMark size={size} />
            <span className="flex flex-col gap-1">
                <span className="brand-wordmark">CES</span>
                {showTagline && <span className="brand-tagline">Continuum Ecosystem Simulator</span>}
            </span>
        </span>
    );
}
