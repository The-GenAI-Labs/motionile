import { cva } from "class-variance-authority";

export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-all outline-none focus-visible:ring-[3px] focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground shadow-xs hover:bg-primary/90",
        destructive: "bg-destructive text-background shadow-xs hover:bg-destructive/90",
        outline: "border bg-surface shadow-xs hover:bg-accent hover:text-accent-foreground",
        secondary: "bg-secondary text-secondary-foreground shadow-xs hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground",
        link: "text-primary underline-offset-4 hover:underline",
        brand:
          "bg-brand text-brand-foreground shadow-lg shadow-brand/25 hover:bg-brand-strong focus-visible:ring-brand/60",
        glass:
          "border border-foreground/15 bg-foreground/5 text-foreground backdrop-blur hover:bg-foreground/10",
        ink: "bg-brand-foreground text-foreground hover:bg-brand-foreground/85 focus-visible:ring-brand-foreground/50",
        "ink-outline":
          "border border-brand-foreground/40 text-brand-foreground hover:bg-brand-foreground/10 focus-visible:ring-brand-foreground/50",
      },
      size: {
        default: "h-9 px-4 py-2 has-[>svg]:px-3",
        sm: "h-8 gap-1.5 rounded-md px-3 has-[>svg]:px-2.5",
        lg: "h-11 rounded-md px-6 text-base has-[>svg]:px-4",
        pill: "h-11 rounded-full! px-6 text-sm has-[>svg]:px-5",
        "pill-lg": "h-12 rounded-full! px-7 text-base has-[>svg]:px-6",
        icon: "size-9",
        "icon-sm": "size-8",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);
