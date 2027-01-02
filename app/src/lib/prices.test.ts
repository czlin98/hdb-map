import { formatPrice } from "./prices";

test.each([
  [270250, "$270k"],
  [417500, "$418k"],
  [999499, "$999k"],
  [999500, "$1.00m"],
  [1188888, "$1.19m"],
])("formats %i as %s", (dollars, label) => {
  expect(formatPrice(dollars)).toBe(label);
});
