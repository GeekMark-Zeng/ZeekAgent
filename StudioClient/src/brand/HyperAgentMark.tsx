import { forwardRef } from "react";
import type { IconProps } from "@phosphor-icons/react";

export const HyperAgentMark = forwardRef<SVGSVGElement, IconProps>(
  function HyperAgentMark({ size = 24, color = "currentColor", weight, mirrored, alt, ...props }, ref) {
    return (
      <svg
        ref={ref}
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 24 24"
        width={size}
        height={size}
        fill="none"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
        {...props}
      >
        {alt && <title>{alt}</title>}
        <g transform={mirrored ? "translate(24 0) scale(-1 1)" : undefined}>
          <path d="M3.15 8.85A9.4 9.4 0 0 1 16 3.48M20.85 15.15A9.4 9.4 0 0 1 8 20.52" />
          <circle cx="3.15" cy="8.85" r="2.25" fill={color} stroke="none" />
          <circle cx="20.85" cy="15.15" r="2.25" fill={color} stroke="none" />
          <path
            d="M12 6.25Q12.9 11.1 17.75 12Q12.9 12.9 12 17.75Q11.1 12.9 6.25 12Q11.1 11.1 12 6.25Z"
            fill={weight === "fill" ? color : "none"}
          />
        </g>
      </svg>
    );
  },
);
