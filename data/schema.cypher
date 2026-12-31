// Verified schema for fyp_trial / neo4j (see SCHEMA.md, 2026-12-08).
// This file documents the graph model. It is NOT run automatically.
// The previous Person/Organization/Team example was unrelated and
// has been removed.
//
//   (:Entity {
//      entity_id: 'us_de|2500734',        // unique key: jurisdiction|company_number
//      name: 'CROWN CASTLE INTERNATIONAL CORP.',  // NOT unique
//      company_number: '2500734',
//      jurisdiction_code: 'us_de'
//   })
//     -[:RELATIONSHIP {
//         relationship_id: '620886068',
//         relationship_type: 'subsidiary',  // branch | subsidiary | share_parcel | control_statement
//         start_date: '2012-12-31',         // YYYY-MM-DD string, often missing
//         end_date: '...',                  // often missing
//         min_share_ownership: 75,          // percent, 0-100 scale, sparse
//         max_share_ownership: 100,
//         min_voting_rights: 75,            // percent, 0-100 scale, very sparse
//         max_voting_rights: 100
//       }]->
//   (:Entity)
//
// Notes:
// - All 12,384 data nodes are :Entity; all 6,287 relationships are :RELATIONSHIP.
// - :BRANCH exists in the schema list but has 0 relationships. Do not use it.
// - Recommended (not yet applied): a uniqueness constraint on Entity.entity_id.
//   CREATE CONSTRAINT entity_id_unique IF NOT EXISTS
//   FOR (e:Entity) REQUIRE e.entity_id IS UNIQUE;
