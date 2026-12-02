-- Runs once, when the container initialises an empty data volume.
-- ge500 holds the collected data; ge500_test is the disposable database the
-- DB tests rebuild on every test.
CREATE DATABASE ge500_test OWNER ge500;
