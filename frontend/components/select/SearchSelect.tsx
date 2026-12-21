"use client";

import React, { useEffect, useRef, useState } from "react";
import Button from "@/components/button/Button";
import CheckBox from "@/components/checkbox/CheckBox";
import Search from "@/components/search/Search";

export interface SearchSelectOption {
  value: string;
  label: string;
}

interface CommonProps {
  label: string;
  options: SearchSelectOption[];
  placeholder?: string;
  disabled?: boolean;
}

interface SingleProps extends CommonProps {
  multiple?: false;
  value: string;
  onChange: (value: string) => void;
}

interface MultipleProps extends CommonProps {
  multiple: true;
  value: string[];
  onChange: (value: string[]) => void;
}

// List with text search. Single mode picks one row; multiple mode ticks rows with checkboxes.
// Rows hidden by the search stay selected.
export default function SearchSelect(props: SingleProps | MultipleProps) {
  const { label, options, placeholder = "Выберите…", disabled = false } = props;
  const [open, setOpen] = useState(false),
    [query, setQuery] = useState("");
  const container = useRef<HTMLDivElement>(null),
    header = useRef<HTMLButtonElement>(null),
    panel = useRef<HTMLDivElement>(null);
  const selected = props.multiple ? props.value : props.value ? [props.value] : [];
  const needle = query.trim().toLowerCase();
  const found = needle
    ? options.filter((option) => option.label.toLowerCase().includes(needle))
    : options;

  // A field disabled while its list is open closes the list.
  if (disabled && open) setOpen(false);

  useEffect(() => {
    if (!open) return;
    panel.current?.querySelector("input")?.focus();
    const outside = (event: MouseEvent) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  function close() {
    setOpen(false);
    header.current?.focus();
  }

  function toggle(value: string) {
    if (props.multiple)
      props.onChange(
        props.value.includes(value)
          ? props.value.filter((item) => item !== value)
          : [...props.value, value],
      );
    else {
      props.onChange(value);
      close();
    }
  }

  // Arrow keys move between the search field and the rows, Esc closes the list.
  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    // Enter in the search field must not submit the surrounding form.
    if (event.key === "Enter" && (event.target as HTMLElement).tagName === "INPUT") {
      event.preventDefault();
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const items = Array.from(
      panel.current?.querySelectorAll<HTMLElement>(
        "input, [role=option] .cb-block, [role=option][tabindex]",
      ) || [],
    );
    const index = items.indexOf(document.activeElement as HTMLElement);
    const next = event.key === "ArrowDown" ? index + 1 : index - 1;
    if (next >= 0 && next < items.length) {
      event.preventDefault();
      items[next].focus();
    }
  }

  const summary = props.multiple
    ? selected.length === 1
      ? options.find((option) => option.value === selected[0])?.label
      : selected.length > 1
        ? `Выбрано: ${selected.length}`
        : ""
    : options.find((option) => option.value === props.value)?.label;

  return (
    <div className="native-field search-select" ref={container}>
      <span>{label}</span>
      <div className="search-select-anchor">
        <button
          type="button"
          ref={header}
          aria-label={label}
          aria-haspopup="listbox"
          aria-expanded={open}
          disabled={disabled}
          className={`dropdown-header ${open ? "open" : ""}`}
          onClick={() => setOpen(!open)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" && !open) {
              event.preventDefault();
              setOpen(true);
            }
          }}
        >
          <span className="dropdown-selected">{summary || placeholder}</span>
          <svg
            className={`dropdown-arrow ${open ? "open" : ""}`}
            width="12"
            height="8"
            viewBox="0 0 12 8"
            fill="none"
          >
            <path d="M1 1L6 6L11 1" stroke="currentColor" strokeWidth="2" />
          </svg>
        </button>
        {open && (
          <div className="dropdown-list search-select-panel" ref={panel} onKeyDown={onKeyDown}>
            <Search hint="Поиск" value={query} onChange={setQuery} />
            {props.multiple && (
              <div className="search-select-actions">
                <span>Выбрано: {selected.length}</span>
                <Button
                  title="Выбрать найденные"
                  color="btn-blue"
                  disabled={!found.length}
                  onClick={() =>
                    props.onChange([
                      ...props.value,
                      ...found
                        .map((option) => option.value)
                        .filter((value) => !props.value.includes(value)),
                    ])
                  }
                />
                <Button
                  title="Снять выбор"
                  color="btn-red"
                  disabled={!selected.length}
                  onClick={() => props.onChange([])}
                />
              </div>
            )}
            {found.length ? (
              <ul role="listbox" aria-label={label} aria-multiselectable={props.multiple || undefined}>
                {found.map((option) => {
                  const active = selected.includes(option.value);
                  return props.multiple ? (
                    <li
                      key={option.value}
                      role="option"
                      aria-selected={active}
                      className="dropdown-item"
                      onClick={(event) => {
                        // A click on the checkbox or its text is handled by CheckBox itself.
                        if (!(event.target as HTMLElement).closest(".cb-container"))
                          toggle(option.value);
                      }}
                    >
                      <CheckBox
                        text={option.label}
                        type="blue"
                        state={active}
                        onChange={() => toggle(option.value)}
                      />
                    </li>
                  ) : (
                    <li
                      key={option.value}
                      role="option"
                      aria-selected={active}
                      tabIndex={0}
                      className={`dropdown-item ${active ? "selected" : ""}`}
                      onClick={() => toggle(option.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          toggle(option.value);
                        }
                      }}
                    >
                      {option.label}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="dropdown-item">Ничего не найдено</p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
