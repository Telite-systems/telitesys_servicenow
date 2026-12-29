--
-- PostgreSQL database dump
--

\restrict ckkbVEO6qlRqznU2wfcN7hwPSJ5xOIVQDgYC7bjzLLhWKRIjDMRn4KzAIudiaVA

-- Dumped from database version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: assignstatus; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.assignstatus AS ENUM (
    'UNASSIGNED',
    'ASSIGNED',
    'SERVICED',
    'UNDELIVERED',
    'DELIVERED'
);


--
-- Name: billstatus; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.billstatus AS ENUM (
    'UNPAID',
    'PARTIAL',
    'PAID'
);


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: customer; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    location character varying(100) NOT NULL,
    whatsapp_number character varying(20) NOT NULL,
    device_count integer,
    bill_value double precision
);


--
-- Name: customer_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.customer_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: customer_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.customer_id_seq OWNED BY public.customer.id;


--
-- Name: device; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.device (
    id integer NOT NULL,
    service_id character varying NOT NULL,
    device_type character varying(100) NOT NULL,
    device_name character varying(100) NOT NULL,
    model character varying(100) NOT NULL,
    serial_number character varying(100) NOT NULL,
    issue_description text NOT NULL,
    device_status character varying(100) NOT NULL,
    assign_status public.assignstatus NOT NULL,
    remark text,
    image_filename character varying(255),
    total_cost double precision,
    assigned_to integer,
    added_by integer NOT NULL,
    customer_id integer NOT NULL,
    bill_value double precision,
    amount_received double precision,
    bill_status public.billstatus NOT NULL,
    received_date timestamp without time zone NOT NULL,
    expected_delivery_date timestamp without time zone NOT NULL,
    delivery_date timestamp without time zone,
    expected_budget double precision NOT NULL
);


--
-- Name: device_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.device_history (
    id integer NOT NULL,
    device_id integer NOT NULL,
    service_id integer NOT NULL,
    device_snapshot json NOT NULL,
    customer_snapshot json NOT NULL,
    assigned_user_snapshot json,
    spare_parts_snapshot json,
    total_cost double precision NOT NULL,
    bill_value double precision,
    expected_budget double precision,
    delivered_at timestamp without time zone NOT NULL,
    created_at timestamp without time zone DEFAULT now()
);


--
-- Name: device_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.device_history_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: device_history_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.device_history_id_seq OWNED BY public.device_history.id;


--
-- Name: device_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.device_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: device_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.device_id_seq OWNED BY public.device.id;


--
-- Name: device_update_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.device_update_log (
    id integer NOT NULL,
    device_id integer NOT NULL,
    updated_by integer NOT NULL,
    old_description text,
    new_description text,
    old_expected_delivery_date timestamp without time zone,
    new_expected_delivery_date timestamp without time zone,
    old_assigned_to integer,
    new_assigned_to integer,
    update_reason text,
    updated_at timestamp without time zone DEFAULT now()
);


--
-- Name: device_update_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.device_update_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: device_update_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.device_update_log_id_seq OWNED BY public.device_update_log.id;


--
-- Name: followup; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.followup (
    id integer NOT NULL,
    lead_id integer,
    note text,
    followup_date timestamp without time zone,
    completed boolean,
    created_at timestamp without time zone
);


--
-- Name: followup_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.followup_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: followup_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.followup_id_seq OWNED BY public.followup.id;


--
-- Name: inv_goods_in; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_goods_in (
    id integer NOT NULL,
    ref_no character varying(120),
    vendor character varying(200),
    arrived_date timestamp without time zone,
    created_by integer,
    created_at timestamp without time zone
);


--
-- Name: inv_goods_in_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_goods_in_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_goods_in_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_goods_in_id_seq OWNED BY public.inv_goods_in.id;


--
-- Name: inv_goods_in_line; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_goods_in_line (
    id integer NOT NULL,
    goodsin_id integer NOT NULL,
    item_id integer NOT NULL,
    serial_number character varying(200) NOT NULL,
    billed_to character varying(200),
    serial_item_id integer
);


--
-- Name: inv_goods_in_line_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_goods_in_line_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_goods_in_line_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_goods_in_line_id_seq OWNED BY public.inv_goods_in_line.id;


--
-- Name: inv_goods_out; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_goods_out (
    id integer NOT NULL,
    ref_no character varying(120),
    to_customer character varying(200),
    sent_via character varying(100),
    parcel_details text,
    sent_date timestamp without time zone,
    created_by integer,
    created_at timestamp without time zone
);


--
-- Name: inv_goods_out_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_goods_out_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_goods_out_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_goods_out_id_seq OWNED BY public.inv_goods_out.id;


--
-- Name: inv_goods_out_line; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_goods_out_line (
    id integer NOT NULL,
    goodsout_id integer NOT NULL,
    item_id integer NOT NULL,
    serial_number character varying(200) NOT NULL,
    serial_item_id integer
);


--
-- Name: inv_goods_out_line_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_goods_out_line_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_goods_out_line_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_goods_out_line_id_seq OWNED BY public.inv_goods_out_line.id;


--
-- Name: inv_item; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_item (
    id integer NOT NULL,
    sku character varying(64),
    name character varying(200) NOT NULL,
    item_type character varying(100),
    description text,
    created_at timestamp without time zone
);


--
-- Name: inv_item_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_item_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_item_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_item_id_seq OWNED BY public.inv_item.id;


--
-- Name: inv_serial; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_serial (
    id integer NOT NULL,
    item_id integer NOT NULL,
    serial_number character varying(200) NOT NULL,
    purchase_from character varying(200),
    arrived_date timestamp without time zone,
    billed_to character varying(200),
    location character varying(200),
    status character varying(30),
    created_by integer,
    created_at timestamp without time zone
);


--
-- Name: inv_serial_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_serial_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_serial_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_serial_id_seq OWNED BY public.inv_serial.id;


--
-- Name: inv_transaction; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inv_transaction (
    id integer NOT NULL,
    serial_item_id integer,
    item_id integer,
    change_type character varying(50),
    ref_id integer,
    note text,
    created_by integer,
    created_at timestamp without time zone
);


--
-- Name: inv_transaction_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.inv_transaction_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: inv_transaction_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.inv_transaction_id_seq OWNED BY public.inv_transaction.id;


--
-- Name: lead; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead (
    id integer NOT NULL,
    name character varying(150) NOT NULL,
    phone character varying(40) NOT NULL,
    email character varying(120),
    company character varying(150),
    source character varying(80),
    status character varying(50),
    priority character varying(20),
    assigned_to integer,
    estimated_value double precision,
    next_follow_up timestamp without time zone,
    created_at timestamp without time zone,
    closed_at timestamp without time zone
);


--
-- Name: lead_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.lead_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: lead_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.lead_id_seq OWNED BY public.lead.id;


--
-- Name: lead_note; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_note (
    id integer NOT NULL,
    lead_id integer NOT NULL,
    user_id integer NOT NULL,
    note text NOT NULL,
    created_at timestamp without time zone
);


--
-- Name: lead_note_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.lead_note_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: lead_note_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.lead_note_id_seq OWNED BY public.lead_note.id;


--
-- Name: lead_timeline; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_timeline (
    id integer NOT NULL,
    lead_id integer NOT NULL,
    event_type character varying(50),
    meta json,
    created_by integer,
    created_at timestamp without time zone
);


--
-- Name: lead_timeline_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.lead_timeline_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: lead_timeline_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.lead_timeline_id_seq OWNED BY public.lead_timeline.id;


--
-- Name: service; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.service (
    id integer NOT NULL,
    device_id integer NOT NULL
);


--
-- Name: service_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.service_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: service_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.service_id_seq OWNED BY public.service.id;


--
-- Name: spare_part; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.spare_part (
    id integer NOT NULL,
    spare_name character varying(100) NOT NULL,
    cost integer NOT NULL,
    service_id integer NOT NULL
);


--
-- Name: spare_part_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.spare_part_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: spare_part_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.spare_part_id_seq OWNED BY public.spare_part.id;


--
-- Name: user; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public."user" (
    id integer NOT NULL,
    username character varying(80) NOT NULL,
    password_hash character varying(512) NOT NULL,
    phone_number character varying(20) NOT NULL,
    user_level character varying(128)
);


--
-- Name: user_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: user_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_id_seq OWNED BY public."user".id;


--
-- Name: customer id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer ALTER COLUMN id SET DEFAULT nextval('public.customer_id_seq'::regclass);


--
-- Name: device id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device ALTER COLUMN id SET DEFAULT nextval('public.device_id_seq'::regclass);


--
-- Name: device_history id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_history ALTER COLUMN id SET DEFAULT nextval('public.device_history_id_seq'::regclass);


--
-- Name: device_update_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_update_log ALTER COLUMN id SET DEFAULT nextval('public.device_update_log_id_seq'::regclass);


--
-- Name: followup id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup ALTER COLUMN id SET DEFAULT nextval('public.followup_id_seq'::regclass);


--
-- Name: inv_goods_in id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in ALTER COLUMN id SET DEFAULT nextval('public.inv_goods_in_id_seq'::regclass);


--
-- Name: inv_goods_in_line id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in_line ALTER COLUMN id SET DEFAULT nextval('public.inv_goods_in_line_id_seq'::regclass);


--
-- Name: inv_goods_out id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out ALTER COLUMN id SET DEFAULT nextval('public.inv_goods_out_id_seq'::regclass);


--
-- Name: inv_goods_out_line id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out_line ALTER COLUMN id SET DEFAULT nextval('public.inv_goods_out_line_id_seq'::regclass);


--
-- Name: inv_item id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_item ALTER COLUMN id SET DEFAULT nextval('public.inv_item_id_seq'::regclass);


--
-- Name: inv_serial id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_serial ALTER COLUMN id SET DEFAULT nextval('public.inv_serial_id_seq'::regclass);


--
-- Name: inv_transaction id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_transaction ALTER COLUMN id SET DEFAULT nextval('public.inv_transaction_id_seq'::regclass);


--
-- Name: lead id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead ALTER COLUMN id SET DEFAULT nextval('public.lead_id_seq'::regclass);


--
-- Name: lead_note id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_note ALTER COLUMN id SET DEFAULT nextval('public.lead_note_id_seq'::regclass);


--
-- Name: lead_timeline id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_timeline ALTER COLUMN id SET DEFAULT nextval('public.lead_timeline_id_seq'::regclass);


--
-- Name: service id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service ALTER COLUMN id SET DEFAULT nextval('public.service_id_seq'::regclass);


--
-- Name: spare_part id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.spare_part ALTER COLUMN id SET DEFAULT nextval('public.spare_part_id_seq'::regclass);


--
-- Name: user id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user" ALTER COLUMN id SET DEFAULT nextval('public.user_id_seq'::regclass);


--
-- Name: customer customer_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer
    ADD CONSTRAINT customer_pkey PRIMARY KEY (id);


--
-- Name: customer customer_whatsapp_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer
    ADD CONSTRAINT customer_whatsapp_number_key UNIQUE (whatsapp_number);


--
-- Name: device_history device_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_history
    ADD CONSTRAINT device_history_pkey PRIMARY KEY (id);


--
-- Name: device device_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device
    ADD CONSTRAINT device_pkey PRIMARY KEY (id);


--
-- Name: device device_service_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device
    ADD CONSTRAINT device_service_id_key UNIQUE (service_id);


--
-- Name: device_update_log device_update_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_update_log
    ADD CONSTRAINT device_update_log_pkey PRIMARY KEY (id);


--
-- Name: followup followup_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup
    ADD CONSTRAINT followup_pkey PRIMARY KEY (id);


--
-- Name: inv_goods_in_line inv_goods_in_line_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in_line
    ADD CONSTRAINT inv_goods_in_line_pkey PRIMARY KEY (id);


--
-- Name: inv_goods_in inv_goods_in_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in
    ADD CONSTRAINT inv_goods_in_pkey PRIMARY KEY (id);


--
-- Name: inv_goods_out_line inv_goods_out_line_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out_line
    ADD CONSTRAINT inv_goods_out_line_pkey PRIMARY KEY (id);


--
-- Name: inv_goods_out inv_goods_out_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out
    ADD CONSTRAINT inv_goods_out_pkey PRIMARY KEY (id);


--
-- Name: inv_item inv_item_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_item
    ADD CONSTRAINT inv_item_pkey PRIMARY KEY (id);


--
-- Name: inv_item inv_item_sku_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_item
    ADD CONSTRAINT inv_item_sku_key UNIQUE (sku);


--
-- Name: inv_serial inv_serial_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_serial
    ADD CONSTRAINT inv_serial_pkey PRIMARY KEY (id);


--
-- Name: inv_transaction inv_transaction_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_transaction
    ADD CONSTRAINT inv_transaction_pkey PRIMARY KEY (id);


--
-- Name: lead_note lead_note_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_note
    ADD CONSTRAINT lead_note_pkey PRIMARY KEY (id);


--
-- Name: lead lead_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead
    ADD CONSTRAINT lead_pkey PRIMARY KEY (id);


--
-- Name: lead_timeline lead_timeline_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_timeline
    ADD CONSTRAINT lead_timeline_pkey PRIMARY KEY (id);


--
-- Name: service service_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service
    ADD CONSTRAINT service_pkey PRIMARY KEY (id);


--
-- Name: spare_part spare_part_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.spare_part
    ADD CONSTRAINT spare_part_pkey PRIMARY KEY (id);


--
-- Name: inv_serial uq_item_serial; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_serial
    ADD CONSTRAINT uq_item_serial UNIQUE (item_id, serial_number);


--
-- Name: user user_phone_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT user_phone_number_key UNIQUE (phone_number);


--
-- Name: user user_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT user_pkey PRIMARY KEY (id);


--
-- Name: user user_username_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public."user"
    ADD CONSTRAINT user_username_key UNIQUE (username);


--
-- Name: ix_device_update_log_device_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_device_update_log_device_id ON public.device_update_log USING btree (device_id);


--
-- Name: ix_inv_serial_serial_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_inv_serial_serial_number ON public.inv_serial USING btree (serial_number);


--
-- Name: ix_lead_phone; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_phone ON public.lead USING btree (phone);


--
-- Name: device device_added_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device
    ADD CONSTRAINT device_added_by_fkey FOREIGN KEY (added_by) REFERENCES public."user"(id);


--
-- Name: device device_assigned_to_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device
    ADD CONSTRAINT device_assigned_to_fkey FOREIGN KEY (assigned_to) REFERENCES public."user"(id);


--
-- Name: device device_customer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device
    ADD CONSTRAINT device_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customer(id);


--
-- Name: device_update_log device_update_log_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_update_log
    ADD CONSTRAINT device_update_log_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public."user"(id);


--
-- Name: followup followup_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup
    ADD CONSTRAINT followup_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.lead(id);


--
-- Name: inv_goods_in inv_goods_in_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in
    ADD CONSTRAINT inv_goods_in_created_by_fkey FOREIGN KEY (created_by) REFERENCES public."user"(id);


--
-- Name: inv_goods_in_line inv_goods_in_line_goodsin_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in_line
    ADD CONSTRAINT inv_goods_in_line_goodsin_id_fkey FOREIGN KEY (goodsin_id) REFERENCES public.inv_goods_in(id);


--
-- Name: inv_goods_in_line inv_goods_in_line_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in_line
    ADD CONSTRAINT inv_goods_in_line_item_id_fkey FOREIGN KEY (item_id) REFERENCES public.inv_item(id);


--
-- Name: inv_goods_in_line inv_goods_in_line_serial_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_in_line
    ADD CONSTRAINT inv_goods_in_line_serial_item_id_fkey FOREIGN KEY (serial_item_id) REFERENCES public.inv_serial(id);


--
-- Name: inv_goods_out inv_goods_out_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out
    ADD CONSTRAINT inv_goods_out_created_by_fkey FOREIGN KEY (created_by) REFERENCES public."user"(id);


--
-- Name: inv_goods_out_line inv_goods_out_line_goodsout_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out_line
    ADD CONSTRAINT inv_goods_out_line_goodsout_id_fkey FOREIGN KEY (goodsout_id) REFERENCES public.inv_goods_out(id);


--
-- Name: inv_goods_out_line inv_goods_out_line_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out_line
    ADD CONSTRAINT inv_goods_out_line_item_id_fkey FOREIGN KEY (item_id) REFERENCES public.inv_item(id);


--
-- Name: inv_goods_out_line inv_goods_out_line_serial_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_goods_out_line
    ADD CONSTRAINT inv_goods_out_line_serial_item_id_fkey FOREIGN KEY (serial_item_id) REFERENCES public.inv_serial(id);


--
-- Name: inv_serial inv_serial_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_serial
    ADD CONSTRAINT inv_serial_created_by_fkey FOREIGN KEY (created_by) REFERENCES public."user"(id);


--
-- Name: inv_serial inv_serial_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_serial
    ADD CONSTRAINT inv_serial_item_id_fkey FOREIGN KEY (item_id) REFERENCES public.inv_item(id);


--
-- Name: inv_transaction inv_transaction_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_transaction
    ADD CONSTRAINT inv_transaction_created_by_fkey FOREIGN KEY (created_by) REFERENCES public."user"(id);


--
-- Name: inv_transaction inv_transaction_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_transaction
    ADD CONSTRAINT inv_transaction_item_id_fkey FOREIGN KEY (item_id) REFERENCES public.inv_item(id);


--
-- Name: inv_transaction inv_transaction_serial_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inv_transaction
    ADD CONSTRAINT inv_transaction_serial_item_id_fkey FOREIGN KEY (serial_item_id) REFERENCES public.inv_serial(id);


--
-- Name: lead lead_assigned_to_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead
    ADD CONSTRAINT lead_assigned_to_fkey FOREIGN KEY (assigned_to) REFERENCES public."user"(id);


--
-- Name: lead_note lead_note_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_note
    ADD CONSTRAINT lead_note_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.lead(id);


--
-- Name: lead_note lead_note_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_note
    ADD CONSTRAINT lead_note_user_id_fkey FOREIGN KEY (user_id) REFERENCES public."user"(id);


--
-- Name: lead_timeline lead_timeline_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_timeline
    ADD CONSTRAINT lead_timeline_created_by_fkey FOREIGN KEY (created_by) REFERENCES public."user"(id);


--
-- Name: lead_timeline lead_timeline_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_timeline
    ADD CONSTRAINT lead_timeline_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.lead(id);


--
-- Name: service service_device_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service
    ADD CONSTRAINT service_device_id_fkey FOREIGN KEY (device_id) REFERENCES public.device(id);


--
-- Name: spare_part spare_part_service_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.spare_part
    ADD CONSTRAINT spare_part_service_id_fkey FOREIGN KEY (service_id) REFERENCES public.service(id);


--
-- PostgreSQL database dump complete
--

\unrestrict ckkbVEO6qlRqznU2wfcN7hwPSJ5xOIVQDgYC7bjzLLhWKRIjDMRn4KzAIudiaVA

