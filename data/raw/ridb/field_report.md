# RIDB field report

Source: RIDB API (https://ridb.recreation.gov/api/v1), downloaded 2026-11-10 23:08 UTC.

A field counts as filled when it is not empty. For campsite attributes,
"zero" means the value is 0, which in RIDB usually means "not measured" rather than a real 0.

## Campgrounds

| Field | Upper Pines | North Pines | Blackwoods | Seawall |
|---|---|---|---|---|
| FacilityName | yes | yes | yes | yes |
| FacilityDescription | yes | yes | yes | yes |
| FacilityDirections | yes | yes | yes | yes |
| FacilityLatitude | yes | yes | yes | yes |
| FacilityLongitude | yes | yes | yes | yes |
| FacilityPhone | yes | yes | yes | yes |
| FacilityEmail | **missing** | **missing** | yes | **missing** |
| FacilityReservationURL | **missing** | **missing** | **missing** | **missing** |
| FacilityUseFeeDescription | **missing** | **missing** | yes | yes |
| FacilityAdaAccess | yes | yes | yes | yes |
| StayLimit | **missing** | **missing** | **missing** | **missing** |
| Reservable | yes | yes | yes | yes |
| FACILITYADDRESS | yes | yes | yes | yes |
| ACTIVITY | yes | yes | yes | yes |
| MEDIA | yes | yes | yes | yes |
| LINK | yes | yes | yes | yes |

## Campsites

| | Upper Pines | North Pines | Blackwoods | Seawall |
|---|---|---|---|---|
| Number of campsites | 240 | 99 | 292 | 210 |
| CampsiteName | 100% | 100% | 100% | 100% |
| CampsiteType | 100% | 100% | 100% | 100% |
| TypeOfUse | 100% | 100% | 100% | 100% |
| Loop | 100% | 100% | 100% | 99% |
| CampsiteLatitude | 100% | 100% | 100% | 100% |
| CampsiteLongitude | 100% | 100% | 100% | 100% |
| CampsiteReservable | 100% | 100% | 100% | 100% |
| CampsiteAccessible | 100% | 100% | 100% | 100% |
| ATTRIBUTES | 100% | 100% | 100% | 100% |
| PERMITTEDEQUIPMENT | 100% | 100% | 100% | 100% |
| ENTITYMEDIA | 100% | 94% | 97% | 100% |

## Campsite attributes

Share of campsites that have each attribute (and share where it is 0).

| Attribute | Upper Pines | North Pines | Blackwoods | Seawall |
|---|---|---|---|---|
| Accessibility | 4% | 5% | 5% | 6% |
| Accessible Occupant Message | 4% | 5% | 0% | 0% |
| Base Number of People | 0% | 99% | 93% | 0% |
| Base Number of Vehicles | 0% | 99% | 93% (zero: 93%) | 0% |
| Bed Type | 0% | 0% | 0% | 0% |
| Campfire Allowed | 99% | 92% | 100% | 100% |
| Capacity/Size Rating | 100% | 83% | 99% | 98% |
| Checkin Time | 100% | 100% | 100% | 100% |
| Checkout Time | 100% | 100% | 100% | 100% |
| Condition Rating | 0% | 0% | 0% | 0% |
| Double Driveway | 17% | 37% | 0% | 0% |
| Driveway Entry | 100% | 95% | 24% | 100% |
| Driveway Grade | 11% | 4% | 99% | 100% |
| Driveway Length | 92% (zero: 92%) | 94% (zero: 94%) | 100% | 100% (zero: 1%) |
| Driveway Surface | 94% | 65% | 100% | 100% |
| Electricity Hookup | 0% | 0% | 0% | 0% |
| GRILLS | 0% | 0% | 100% | 69% |
| Grills/Fire Ring | 0% | 0% | 0% | 31% |
| Hike In Distance to Site | 0% | 0% | 0% | 49% (zero: 0%) |
| IS EQUIPMENT MANDATORY | 100% | 100% | 100% | 100% |
| Location Rating | 0% | 0% | 2% | 100% |
| Max Num of Horses | 0% | 0% | 0% | 0% |
| Max Num of People | 100% | 100% | 100% | 100% |
| Max Num of Vehicles | 100% | 95% | 100% | 100% |
| Max Vehicle Length | 100% (zero: 1%) | 100% | 24% | 100% (zero: 0%) |
| Min Num of People | 2% | 100% | 100% | 100% |
| Min Num of Vehicles | 0% | 0% | 2% (zero: 1%) | 22% |
| Num of Bedrooms | 0% (zero: 0%) | 1% (zero: 1%) | 0% | 0% |
| Num of Beds | 0% | 0% | 0% | 0% |
| Num of Rooms | 0% | 0% | 0% | 0% |
| Pets Allowed | 100% | 94% | 100% | 100% |
| Picnic Table | 0% | 0% | 100% | 100% |
| Placed on Map | 100% | 93% | 93% | 91% |
| Proximity to Water | 0% | 14% | 0% | 0% |
| Shade | 44% | 45% | 99% | 96% |
| Shower/Bath Type | 0% | 0% | 0% | 0% |
| Site Access | 0% | 0% | 100% | 100% |
| Site Height/Overhead Clearance | 0% | 0% | 100% | 100% (zero: 1%) |
| Site Length | 91% (zero: 91%) | 94% (zero: 94%) | 0% | 0% |
| Site Rating | 0% | 1% | 1% | 100% |
| Site Width | 92% (zero: 92%) | 94% (zero: 94%) | 0% | 0% |
| Tent Pad | 0% | 0% | 0% | 78% |
| Tent Pad Length | 0% | 0% | 0% | 78% |
| Tent Pad Width | 0% | 0% | 0% | 78% |
| Water Hookup | 0% | 0% | 0% | 0% |
