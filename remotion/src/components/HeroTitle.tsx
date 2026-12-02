import {
  AbsoluteFill,
  Img,
  staticFile,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

type HeroTitleProps = {
  title: string;
  subtitle?: string;
  /** Color of the leading accent characters and the underline. */
  accentColor?: string;
  /** Color of the remaining title characters. Pass the theme's textColor. */
  textColor?: string;
  /** Subtitle color. */
  subtitleColor?: string;
  /**
   * Scrim painted behind the title so it separates from whatever is underneath.
   * Defaults to a dark wash; a light theme must pass a light one, otherwise the
   * scrim darkens the backdrop and cancels out the theme's dark text.
   */
  scrimBackground?: string;
  /** Modo vertical (9:16): titulo no topo em cartao claro, sem escurecer o video. */
  vertical?: boolean;
  /** Logo da marca (arquivo em public/), mostrado acima do titulo no modo vertical. */
  logoSrc?: string;
  /** Aparece pronto no quadro 0 (capa), sem animacao de entrada. */
  instant?: boolean;
  /** Linha extra em negrito abaixo do subtitulo. */
  note?: string;
};

const DEFAULT_SCRIM =
  "radial-gradient(ellipse at center, rgba(15,23,42,0.35) 0%, rgba(15,23,42,0.55) 100%)";

export const HeroTitle: React.FC<HeroTitleProps> = ({
  title,
  subtitle,
  accentColor = "#22D3EE",
  textColor = "#F8FAFC",
  subtitleColor = "#A78BFA",
  scrimBackground = DEFAULT_SCRIM,
  vertical = false,
  logoSrc,
  instant = false,
  note,
}) => {
  const frame0 = useCurrentFrame();
  const frame = instant ? frame0 + 1000 : frame0;
  const { fps } = useVideoConfig();

  // Staggered letter-by-letter spring
  const titleChars = title.split("");

  return (
    <AbsoluteFill
      style={{
        justifyContent: vertical ? "flex-start" : "center",
        alignItems: "center",
        background: vertical ? "none" : scrimBackground,
        paddingTop: vertical ? 150 : 0,
      }}
    >
      <div style={{ textAlign: "center", maxWidth: "88%", ...(vertical ? {background: "rgba(255,255,255,0.88)", borderRadius: 28, padding: "34px 44px", boxShadow: "0 12px 40px rgba(0,0,0,0.18)"} : {}) }}>
        {vertical && logoSrc && (
          <Img src={staticFile(logoSrc)} style={{ height: 58, marginBottom: 18, opacity: spring({ frame, fps, config: { damping: 20 } }) }} />
        )}
        {/* Main title with per-character spring */}
        <div
          style={{
            fontSize: vertical ? 80 : 72,
            fontWeight: 800,
            fontFamily: "Space Grotesk, Inter, system-ui, sans-serif",
            lineHeight: 1.2,
            display: "flex",
            justifyContent: "center",
            flexWrap: "wrap",
            gap: 0,
          }}
        >
          {titleChars.map((char, i) => {
            const delay = i * 1.2;
            const charSpring = spring({
              frame: frame - delay,
              fps,
              config: { damping: 12, stiffness: 150 },
            });

            return (
              <span
                key={i}
                style={{
                  display: "inline-block",
                  opacity: charSpring,
                  transform: `translateY(${interpolate(charSpring, [0, 1], [30, 0])}px)`,
                  color: i < (vertical ? title.indexOf(" ") : 8) ? accentColor : (vertical ? "#111827" : textColor), // Accent first word
                  whiteSpace: char === " " ? "pre" : undefined,
                  minWidth: char === " " ? "0.3em" : undefined,
                }}
              >
                {char}
              </span>
            );
          })}
        </div>

        {/* Subtitle */}
        {subtitle && (
          <div
            style={{
              marginTop: 20,
              opacity: spring({
                frame: frame - titleChars.length * 1.2 - 5,
                fps,
                config: { damping: 20 },
              }),
              fontSize: vertical ? 38 : 28,
              fontWeight: 400,
              color: vertical ? "#4B5563" : subtitleColor,
              fontFamily: "Space Grotesk, Inter, system-ui, sans-serif",
              letterSpacing: "0.1em",
              textTransform: "uppercase",
            }}
          >
            {subtitle}
          </div>
        )}

        {note && (
          <div style={{ marginTop: 14, fontSize: vertical ? 30 : 24, fontWeight: 700, color: "#111827", fontFamily: "Space Grotesk, Inter, system-ui, sans-serif", opacity: spring({ frame: frame - titleChars.length * 1.2 - 10, fps, config: { damping: 20 } }) }}>
            {note}
          </div>
        )}

        {/* Animated underline */}
        <div
          style={{
            margin: "24px auto 0",
            height: 3,
            backgroundColor: accentColor,
            borderRadius: 2,
            width: interpolate(
              spring({
                frame: frame - 15,
                fps,
                config: { damping: 15, stiffness: 60 },
              }),
              [0, 1],
              [0, 400]
            ),
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
