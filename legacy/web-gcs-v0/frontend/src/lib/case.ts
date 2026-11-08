const toCamelKey = (input: string) =>
  input.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase());

export const camelize = <T>(value: T): T => {
  if (Array.isArray(value)) {
    return value.map((item) => camelize(item)) as T;
  }

  if (value && typeof value === "object") {
    return Object.entries(value).reduce<Record<string, unknown>>((acc, [key, nested]) => {
      acc[toCamelKey(key)] = camelize(nested);
      return acc;
    }, {}) as T;
  }

  return value;
};
