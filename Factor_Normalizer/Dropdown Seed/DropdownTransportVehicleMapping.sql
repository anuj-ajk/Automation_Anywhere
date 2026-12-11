-- =============================================================================
-- Seed      : DropdownTransportVehicleMapping.sql
-- Target    : esgdb (MySQL 8.4)
-- Source    : DropdownTransportVehicleMapping in esgdb, 14 row(s), 2026-12-10 11:59.
-- Generated : scripts/generate-seeds.py (run it again to refresh this file; don't edit by hand).
--
-- Requires  : RefTransportCategory (seed/RefTransportCategory.sql), RefVehicleType (seed/RefVehicleType.sql).
--
-- Merge on Id / TransportCategoryName, VehicleName: new rows are inserted, existing rows are updated in place
-- (Ids kept, so rows that reference them stay linked). Rows not in this file are left alone.
--
-- Re-runnable.
-- =============================================================================

SET NAMES utf8mb4;

START TRANSACTION;

INSERT INTO `DropdownTransportVehicleMapping` (`Id`, `TransportCategoryName`, `VehicleName`, `TransportCategoryId`, `VehicleTypeId`, `IsActive`, `SourceReference`, `CreatedBy`, `IsDeleted`) VALUES
	(1,  'Air',             'Air plane',  3, 1, 1, 'EKB', 'anuj.kumar', 0),
	(2,  'Company car',     'Van',        1, 2, 1, 'EKB', 'anuj.kumar', 0),
	(3,  'Company car',     'Car',        1, 3, 1, 'EKB', 'anuj.kumar', 0),
	(4,  'Company car',     'Motorbike',  1, 4, 1, 'EKB', 'anuj.kumar', 0),
	(5,  'Company car',     'Road all',   1, 6, 1, 'EKB', 'anuj.kumar', 0),
	(6,  'Fleet vehicle',   'Van',        6, 2, 1, 'EKB', 'anuj.kumar', 0),
	(7,  'Fleet vehicle',   'HGV',        6, 5, 1, 'EKB', 'anuj.kumar', 0),
	(8,  'Fleet vehicle',   'Road all',   6, 6, 1, 'EKB', 'anuj.kumar', 0),
	(9,  'Grey fleet',      'Van',        2, 2, 1, 'EKB', 'anuj.kumar', 0),
	(10, 'Grey fleet',      'Car',        2, 3, 1, 'EKB', 'anuj.kumar', 0),
	(11, 'Grey fleet',      'Motorbike',  2, 4, 1, 'EKB', 'anuj.kumar', 0),
	(12, 'Grey fleet',      'Road all',   2, 6, 1, 'EKB', 'anuj.kumar', 0),
	(13, 'Onsite Vehicles', 'Other',      5, 8, 1, 'EKB', 'anuj.kumar', 0),
	(14, 'Sea',             'Sea vessel', 4, 7, 1, 'EKB', 'anuj.kumar', 0) AS n
ON DUPLICATE KEY UPDATE
	`TransportCategoryName` = n.`TransportCategoryName`,
	`VehicleName` = n.`VehicleName`,
	`TransportCategoryId` = n.`TransportCategoryId`,
	`VehicleTypeId` = n.`VehicleTypeId`,
	`IsActive` = n.`IsActive`,
	`SourceReference` = n.`SourceReference`,
	`CreatedBy` = n.`CreatedBy`,
	`IsDeleted` = n.`IsDeleted`;

COMMIT;
