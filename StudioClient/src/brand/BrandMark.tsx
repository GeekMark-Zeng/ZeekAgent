import { forwardRef } from "react";
import type { IconProps } from "@phosphor-icons/react";
import mark from "./mark.json";

export const BrandMark = forwardRef<SVGSVGElement, IconProps>(
  function BrandMark(
    {
      size = 24,
      color = "currentColor",
      alt = mark.name,
      weight: _weight,
      mirrored: _mirrored,
      ...props
    },
    ref,
  ) {
    return (
      <svg
        ref={ref}
        xmlns="http://www.w3.org/2000/svg"
        width={size}
        height={size}
        viewBox={mark.viewBox}
        fill={color}
        {...props}
      >
        <title>{alt}</title>
        <path fillRule="evenodd" d={mark.path} />
      </svg>
    );
  },
);
