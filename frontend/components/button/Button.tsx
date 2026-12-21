"use client";

import React from "react";

interface ButtonProps {
  title?: string;
  color: string;
  onClick: () => void;
  disabled?: boolean;
  children?: React.ReactNode;
  style?: React.CSSProperties;
  className?: string;
}

const Button: React.FC<ButtonProps> = ({
  title,
  color,
  onClick,
  disabled,
  children,
  style,
  className,
}) => {
  return (
    <button
      type="button"
      title={title}
      aria-label={children ? title : undefined}
      onClick={onClick}
      disabled={disabled}
      className={`btn ${color}${className ? ` ${className}` : ""}`}
      style={style}
    >
      {children ? children : title}
    </button>
  );
};

export default Button;
