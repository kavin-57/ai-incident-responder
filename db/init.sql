CREATE TABLE stock (
    sku        text    PRIMARY KEY,
    name       text    NOT NULL,
    unit_price integer NOT NULL,
    quantity   bigint  NOT NULL CHECK (quantity >= 0)
);

-- Effectively unlimited, so synthetic traffic never runs the shop out of stock.
INSERT INTO stock (sku, name, unit_price, quantity) VALUES
    ('keyboard', 'Keyboard', 2500, 1000000000),
    ('mouse',    'Mouse',    900,  1000000000),
    ('monitor',  'Monitor',  14000, 1000000000),
    ('headset',  'Headset',  3200, 1000000000);
