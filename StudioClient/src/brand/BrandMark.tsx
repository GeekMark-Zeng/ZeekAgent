import { forwardRef, useId } from "react";
import type { IconProps } from "@phosphor-icons/react";
import mark from "./mark.json";

export const BrandMark = forwardRef<SVGSVGElement, IconProps>(
  function BrandMark(
    {
      size = 24,
      color: _color,
      alt = mark.name,
      weight: _weight,
      mirrored: _mirrored,
      ...props
    },
    ref,
  ) {
    const gradientId = useId();
    return (
      <svg
        ref={ref}
        xmlns="http://www.w3.org/2000/svg"
        width={size}
        height={size}
        viewBox={mark.viewBox}
        fill="none"
        {...props}
      >
        <title>{alt}</title>
        <defs>
          <linearGradient id={gradientId} {...mark.gradient}>
            {mark.stops.map((stop) => (
              <stop
                key={stop.offset}
                offset={stop.offset}
                stopColor={stop.color}
              />
            ))}
          </linearGradient>
        </defs>
        <path
          d={mark.outline.path}
          stroke={`url(#${gradientId})`}
          strokeWidth={mark.outline.width}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path d={mark.accent.path} fill={mark.accent.color} />
      </svg>
    );
  },
);
